"""Regression and structural validation tests against sample requests and worked sample outputs."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agents.planning_agent import CampaignPlanningAgent
from config import get_config
from evaluation.decision_evaluator import evaluate_decision
from evaluation.evidence_evaluator import evaluate_evidence
from evaluation.output_validator import validate_output_csv
from evaluation.reasoning_evaluator import evaluate_reasoning
from tools.csv_tools import export_predictions_csv, load_marketing_requests
from tools.database_tools import DatasetRepository


def test_sample_regression_against_worked_plans(tmp_path: Path):
    cfg = get_config()
    samples = load_marketing_requests(cfg.dataset_dir / "sample_marketing_requests.csv")
    with open(cfg.dataset_dir / "sample_output.csv", "r", encoding="utf-8") as f:
        gold_by_id = {r["case_id"]: r for r in csv.DictReader(f)}

    repo = DatasetRepository(cfg.dataset_dir)
    agent = CampaignPlanningAgent(repo=repo, dataset_dir=cfg.dataset_dir, cache_dir=tmp_path / "cache")

    plans = []
    for req in samples:
        plan = agent.run(req)
        plans.append(plan)

        gold = gold_by_id[req.case_id]
        gold_allocs = sorted((x["ad_variant_id"], x["scope"]["scope_id"], float(x["allocation_usd"])) for x in json.loads(gold["allocations_json"]))
        pred_allocs = sorted((a.ad_variant_id, a.scope.scope_id, float(a.allocation_usd)) for a in plan.allocations)
        assert pred_allocs == gold_allocs, f"{req.case_id} alloc mismatch: {pred_allocs} != {gold_allocs}"
        assert abs(plan.unallocated_budget_usd - float(gold["unallocated_budget_usd"])) < 1e-4

        assert evaluate_evidence(plan, req, repo)["verdict"] == "PASS"
        rs = evaluate_reasoning(plan, req, repo)
        assert rs["metric_verdict"] == "PASS"
        assert rs["comparison_verdict"] == "PASS"
        assert evaluate_decision(plan, req, repo)["verdict"] == "PASS"

    out_csv = tmp_path / "sample_out.csv"
    export_predictions_csv(plans, out_csv)
    csv_val = validate_output_csv(out_csv, [r.case_id for r in samples])
    assert csv_val["valid"] is True
