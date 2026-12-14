"""CSV input loading and strict output.csv serialization tools."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterable, List, Optional

from models.schemas import CampaignPlan, MarketingRequest
from utils.json_utils import compact_json

REQUIRED_OUTPUT_COLUMNS = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]


def _opt_float(val: Optional[str]) -> Optional[float]:
    if val is None or str(val).strip() == "":
        return None
    return float(val)


def load_marketing_requests(csv_path: Path) -> List[MarketingRequest]:
    """Load marketing requests from a challenge CSV file."""
    requests: List[MarketingRequest] = []
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            requests.append(
                MarketingRequest(
                    case_id=row["case_id"].strip(),
                    campaign_id=row["campaign_id"].strip(),
                    question=row["question"].strip(),
                    as_of=row["as_of"].strip(),
                    decision_deadline=row["decision_deadline"].strip(),
                    budget_usd=float(row["budget_usd"]),
                    objective=row["objective"].strip(),
                    success_event=row["success_event"].strip(),
                    outcome_value_usd=_opt_float(row.get("outcome_value_usd")),
                    incentive_cost_usd=_opt_float(row.get("incentive_cost_usd")),
                    secondary_metric=row["secondary_metric"].strip(),
                    secondary_operator=row["secondary_operator"].strip(),
                    secondary_limit_pct=float(row["secondary_limit_pct"]),
                )
            )
    return requests


def _format_num_for_csv(val: float) -> str:
    """Format numeric unallocated budget cleanly (integer when exact, else rounded)."""
    rounded = round(val, 4)
    if abs(rounded - round(rounded)) < 1e-6:
        return str(int(round(rounded)))
    return str(rounded)


def _dump_model_list(items: Iterable) -> List[dict]:
    """Convert Pydantic models to dicts, dropping None optional keys where cleaner."""
    out = []
    for item in items:
        d = item.model_dump(exclude_none=True)
        out.append(d)
    return out


def _dump_decision_metrics(items: Iterable) -> List[dict]:
    """Serialize decision_metrics preserving explicit null values for pending/unavailable metrics."""
    out = []
    for item in items:
        d = {
            "ad_variant_id": item.ad_variant_id,
            "scope": item.scope.model_dump(),
        }
        if item.spend_usd is not None:
            d["spend_usd"] = item.spend_usd
        if item.qualifying_outcomes is not None:
            d["qualifying_outcomes"] = item.qualifying_outcomes
        d["primary"] = {
            "name": item.primary.name,
            "value": item.primary.value,
            "unit": item.primary.unit,
            "status": item.primary.status,
        }
        sec = {
            "name": item.secondary.name,
            "value": item.secondary.value,
            "unit": item.secondary.unit,
            "status": item.secondary.status,
            "operator": item.secondary.operator,
            "limit": item.secondary.limit,
            "meets_limit": item.secondary.meets_limit,
        }
        if item.secondary.numerator is not None:
            sec["numerator"] = item.secondary.numerator
        if item.secondary.denominator is not None:
            sec["denominator"] = item.secondary.denominator
        d["secondary"] = sec
        out.append(d)
    return out


def _dump_comparisons(items: Iterable) -> List[dict]:
    """Serialize comparisons keeping comparison_id=null for proposed tests."""
    out = []
    for item in items:
        d = {
            "status": item.status,
            "comparison_id": item.comparison_id,
            "arms": item.arms,
            "varied": item.varied,
            "held_fixed": item.held_fixed,
        }
        if item.finding is not None:
            d["finding"] = item.finding
        if item.decision_rule is not None:
            d["decision_rule"] = item.decision_rule
        if item.estimated_cost_usd is not None:
            d["estimated_cost_usd"] = item.estimated_cost_usd
        if item.available_for_test_usd is not None:
            d["available_for_test_usd"] = item.available_for_test_usd
        if item.fits_budget is not None:
            d["fits_budget"] = item.fits_budget
        if item.fits_deadline is not None:
            d["fits_deadline"] = item.fits_deadline
        out.append(d)
    return out


def _dump_creative_recs(items: Iterable) -> List[dict]:
    """Serialize creative recommendations keeping explicit null ad_variant_id if new idea."""
    out = []
    for item in items:
        d = {
            "ad_variant_id": item.ad_variant_id,
            "element": item.element,
            "proposed_change": item.proposed_change,
        }
        if item.reference is not None:
            d["reference"] = item.reference
        if item.reason is not None:
            d["reason"] = item.reason
        if item.source_id is not None:
            d["source_id"] = item.source_id
        out.append(d)
    return out


def export_predictions_csv(plans: List[CampaignPlan], output_path: Path) -> Path:
    """Write CampaignPlan list to output.csv using UTF-8 and LF line endings."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        writer.writerow(REQUIRED_OUTPUT_COLUMNS)
        for plan in plans:
            allocs = [
                {
                    "ad_variant_id": a.ad_variant_id,
                    "scope": {"scope_id": a.scope.scope_id},
                    "allocation_usd": round(a.allocation_usd, 2)
                    if abs(a.allocation_usd - round(a.allocation_usd)) > 1e-6
                    else int(round(a.allocation_usd)),
                }
                for a in plan.allocations
            ]
            row = [
                plan.case_id,
                compact_json(allocs),
                _format_num_for_csv(plan.unallocated_budget_usd),
                compact_json(_dump_decision_metrics(plan.decision_metrics)),
                compact_json(_dump_creative_recs(plan.creative_recommendations)),
                compact_json(_dump_comparisons(plan.comparisons)),
                compact_json(_dump_model_list(plan.evidence_refs)),
                " ".join(plan.rationale.split()),
            ]
            writer.writerow(row)
    return output_path
