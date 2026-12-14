"""Tests for A/B comparison pooling, confounder detection, and test cost/deadline math."""

from __future__ import annotations

import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from config import get_config
from intelligence.ab_testing import analyze_ab_tests, parse_test_slot_constraints
from models.schemas import AdLimit, MarketingRequest, ParsedRequestSpec
from tools.csv_tools import load_marketing_requests
from tools.database_tools import DatasetRepository


def test_poolable_vs_confounded_ab_tests():
    cfg = get_config()
    repo = DatasetRepository(cfg.dataset_dir)
    # ab-test_107 is poolable; ab-test_52 has unlinked refill roster
    for comp_id, expected_poolable in [("ab-test_107", True), ("ab-test_52", False)]:
        # Find deliveries for comp_id
        conn = repo._get_conn("ab_tests")
        dids = [r[0] for r in conn.execute("SELECT delivery_id FROM ab_tests WHERE comparison_id=?", (comp_id,)).fetchall()]
        ab = repo.get_completed_ab_tests(dids)
        dels = {did: repo.get_delivery_by_id(did) for did in dids}
        outs = {}
        for o in repo.get_outcome_reports(dids):
            outs.setdefault(o.delivery_id, []).append(o)
        secs = {}
        for s in repo.get_secondary_metrics(dids):
            secs.setdefault(s.delivery_id, []).append(s)
        ads = {a.ad_id: a for a in repo.get_ad_catalog()}
        req = MarketingRequest(
            case_id="c",
            campaign_id="campaign_01",
            question="Test",
            as_of="2026-12-31",
            decision_deadline="2026-12-31",
            budget_usd=100.0,
            objective="cost_per_outcome",
            success_event=list(outs.values())[0][1].event if len(list(outs.values())[0]) > 1 else list(outs.values())[0][0].event,
            secondary_metric=list(secs.values())[0][0].metric,
            secondary_operator="<=",
            secondary_limit_pct=15.0,
        )
        res = analyze_ab_tests(req, ab, dels, outs, secs, ads, {})
        assert len(res) == 1
        assert res[0].is_poolable is expected_poolable


def test_test_slot_cost_and_deadline_parsing():
    cfg = get_config()
    reqs = {r.case_id: r for r in load_marketing_requests(cfg.dataset_dir / "marketing_requests.csv")}
    r50 = reqs["case_50"]
    repo = DatasetRepository(cfg.dataset_dir)
    scopes = repo.get_case_scopes("case_50")
    lims = repo.get_ad_limits([s.scope_id for s in scopes], as_of=r50.as_of)
    spec = ParsedRequestSpec(
        case_id=r50.case_id,
        campaign_id=r50.campaign_id,
        as_of=r50.as_of,
        decision_deadline=r50.decision_deadline,
        budget_usd=r50.budget_usd,
        objective=r50.objective,
        success_event=r50.success_event,
        secondary_metric=r50.secondary_metric,
        secondary_operator=r50.secondary_operator,
        secondary_limit_pct=r50.secondary_limit_pct,
        test_result_deadline="2026-01-31",
    )
    info = parse_test_slot_constraints(r50, spec, lims)
    assert info["estimated_cost_usd"] == 50.0  # $22 * 2 + $6 setup
    assert info["result_date"] == "2026-01-31"
    assert info["fits_deadline"] is True
