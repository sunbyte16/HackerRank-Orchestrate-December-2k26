"""CLI entry point to run the independent evaluator on existing output.csv and traces."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from config import get_config
from evaluation.evaluator import evaluate_all_cases
from models.schemas import (
    AllocationItem,
    CampaignPlan,
    ComparisonEntry,
    CreativeRecommendation,
    DecisionMetricEntry,
    EvidenceRef,
)
from tools.csv_tools import load_marketing_requests
from tools.database_tools import DatasetRepository


def load_plans_from_csv(csv_path: Path) -> list[CampaignPlan]:
    plans: list[CampaignPlan] = []
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            plans.append(
                CampaignPlan(
                    case_id=row["case_id"],
                    allocations=[AllocationItem(**x) for x in json.loads(row["allocations_json"])],
                    unallocated_budget_usd=float(row["unallocated_budget_usd"]),
                    decision_metrics=[DecisionMetricEntry(**x) for x in json.loads(row["decision_metrics_json"])],
                    creative_recommendations=[CreativeRecommendation(**x) for x in json.loads(row["creative_recommendations_json"])],
                    comparisons=[ComparisonEntry(**x) for x in json.loads(row["comparisons_json"])],
                    evidence_refs=[EvidenceRef(**x) for x in json.loads(row["evidence_refs_json"])],
                    rationale=row["rationale"],
                )
            )
    return plans


def main() -> int:
    cfg = get_config()
    requests = load_marketing_requests(cfg.dataset_dir / "marketing_requests.csv")
    plans = load_plans_from_csv(cfg.output_csv_path)
    repo = DatasetRepository(cfg.dataset_dir)
    usage_file = cfg.eval_dir / "usage_summary.json"
    usage = json.loads(usage_file.read_text(encoding="utf-8")) if usage_file.exists() else {"requests_in_run": len(requests)}

    result = evaluate_all_cases(
        requests=requests,
        plans=plans,
        repo=repo,
        output_csv_path=cfg.output_csv_path,
        eval_md_path=cfg.eval_dir / "evaluation.md",
        usage_md_path=cfg.eval_dir / "usage_report.md",
        usage_summary=usage,
    )
    print(f"Evaluation complete: {result['passed']}/{result['total']} PASSED | CSV valid={result['csv_valid']}")
    return 0 if result["failed"] == 0 and result["csv_valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
