"""Tests for constrained budget optimization, indivisible blocks, and exact reconciliation."""

from __future__ import annotations

import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from intelligence.budget_optimizer import optimize_budget
from intelligence.metric_engine import EvaluatedCandidate
from models.schemas import AdLimit, CaseScope, DeliveryRecord, MarketingRequest, ParsedRequestSpec


def _make_req(obj: str = "cost_per_outcome", budget: float = 100.0) -> tuple[MarketingRequest, ParsedRequestSpec]:
    req = MarketingRequest(
        case_id="case_test",
        campaign_id="campaign_01",
        question="Test",
        as_of="2026-05-10",
        decision_deadline="2026-05-12",
        budget_usd=budget,
        objective=obj,
        success_event="ev",
        secondary_metric="sec",
        secondary_operator="<=",
        secondary_limit_pct=10.0,
    )
    spec = ParsedRequestSpec(
        case_id="case_test",
        campaign_id="campaign_01",
        as_of="2026-05-10",
        decision_deadline="2026-05-12",
        budget_usd=budget,
        objective=obj,
        success_event="ev",
        secondary_metric="sec",
        secondary_operator="<=",
        secondary_limit_pct=10.0,
    )
    return req, spec


def test_budget_respects_ad_cap_scope_cap_and_secondary_limit():
    req, spec = _make_req(budget=120.0)
    sc1 = CaseScope(scope_id="s1", case_id="case_test", country="US", audience="a", platform="FB", channel="feed", eligible=1, max_spend_usd=80.0)
    sc2 = CaseScope(scope_id="s2", case_id="case_test", country="US", audience="a", platform="FB", channel="feed", eligible=0, max_spend_usd=80.0)
    d1 = DeliveryRecord(delivery_id="d1", scope_id="s1", delivery_date="2026-05-01", impressions=1000, clicks=50, spend_usd=50.0, ad_id="ad_1")

    # ad_1 passes secondary, capped at 30; ad_2 passes secondary, higher cost; ad_3 fails secondary; ad_4 in ineligible scope
    c1 = EvaluatedCandidate(ad_id="ad_1", scope=sc1, deliveries=[d1], spend_usd=50.0, qualifying_outcomes=25, outcome_status="confirmed", secondary_value_pct=5.0, secondary_status="confirmed", meets_limit=True, ad_limit=AdLimit(limit_id="l1", scope_id="s1", ad_id="ad_1", max_spend_usd=30.0, effective_on="2026-05-05", reported_on="2026-05-05", reason="cap"))
    c2 = EvaluatedCandidate(ad_id="ad_2", scope=sc1, deliveries=[d1], spend_usd=50.0, qualifying_outcomes=10, outcome_status="confirmed", secondary_value_pct=4.0, secondary_status="confirmed", meets_limit=True)
    c3 = EvaluatedCandidate(ad_id="ad_3", scope=sc1, deliveries=[d1], spend_usd=50.0, qualifying_outcomes=40, outcome_status="confirmed", secondary_value_pct=15.0, secondary_status="confirmed", meets_limit=False)
    c4 = EvaluatedCandidate(ad_id="ad_4", scope=sc2, deliveries=[d1], spend_usd=50.0, qualifying_outcomes=40, outcome_status="confirmed", secondary_value_pct=2.0, secondary_status="confirmed", meets_limit=True)

    res = optimize_budget(req, spec, [c1, c2, c3, c4], {})
    allocs = {(a.ad_variant_id, a.scope.scope_id): a.allocation_usd for a in res.allocations}
    assert allocs == {("ad_1", "s1"): 30.0, ("ad_2", "s1"): 50.0}
    assert res.unallocated_budget_usd == 40.0


def test_indivisible_block_not_partially_allocated():
    req, spec = _make_req(budget=100.0)
    sc1 = CaseScope(scope_id="s1", case_id="case_test", country="US", audience="a", platform="FB", channel="feed", eligible=1, max_spend_usd=150.0)
    d1 = DeliveryRecord(delivery_id="d1", scope_id="s1", delivery_date="2026-05-01", impressions=1000, clicks=50, spend_usd=50.0, ad_id="ad_1")
    lim = AdLimit(limit_id="l1", scope_id="s1", ad_id="ad_1", max_spend_usd=120.0, effective_on="2026-05-05", reported_on="2026-05-05", reason="Signed indivisible booking: $120 total. No partial placement.", is_indivisible_block=True, indivisible_block_price=120.0)
    c1 = EvaluatedCandidate(ad_id="ad_1", scope=sc1, deliveries=[d1], spend_usd=50.0, qualifying_outcomes=20, outcome_status="confirmed", secondary_value_pct=5.0, secondary_status="confirmed", meets_limit=True, ad_limit=lim)

    res = optimize_budget(req, spec, [c1], {})
    assert res.allocations == []
    assert res.unallocated_budget_usd == 100.0
