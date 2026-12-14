"""Independent Metric, Creative, and Comparison Reasoning Evaluator."""

from __future__ import annotations

from typing import Any, Dict, List

from intelligence.metric_engine import evaluate_secondary_limit
from models.schemas import CampaignPlan, MarketingRequest
from tools.database_tools import DatasetRepository


def evaluate_reasoning(
    plan: CampaignPlan,
    request: MarketingRequest,
    repo: DatasetRepository,
) -> Dict[str, Any]:
    """Independently verify metric math, status handling, creative refs, and A/B test reasoning."""
    metric_failures: List[str] = []
    creative_failures: List[str] = []
    comparison_failures: List[str] = []

    scopes = {s.scope_id: s for s in repo.get_case_scopes(request.case_id)}
    ads = {a.ad_id: a for a in repo.get_ad_catalog(campaign_id=request.campaign_id)}

    # 1. Verify decision_metrics arithmetic and status invariants
    for dm in plan.decision_metrics:
        sid = dm.scope.scope_id
        if sid not in scopes or scopes[sid].eligible != 1:
            metric_failures.append(f"decision_metrics includes non-eligible scope {sid}")
        if dm.primary.status in ("pending", "unavailable") and dm.primary.value is not None:
            metric_failures.append(f"{dm.ad_variant_id}@{sid}: non-null primary value with status {dm.primary.status}")
        if dm.secondary.status in ("pending", "unavailable") and dm.secondary.value is not None:
            metric_failures.append(f"{dm.ad_variant_id}@{sid}: non-null secondary value with status {dm.secondary.status}")
        if dm.secondary.status == "confirmed":
            if dm.secondary.value is None or dm.secondary.meets_limit is None:
                metric_failures.append(f"{dm.ad_variant_id}@{sid}: confirmed secondary missing value or meets_limit")
            elif dm.secondary.numerator is not None and dm.secondary.denominator:
                exact = (dm.secondary.numerator / dm.secondary.denominator) * 100.0
                if abs(exact - dm.secondary.value) > 0.05:
                    metric_failures.append(f"{dm.ad_variant_id}@{sid}: secondary rate {dm.secondary.value} != {exact:.2f}")
                exp_meets = evaluate_secondary_limit(exact, request.secondary_operator, request.secondary_limit_pct)
                if dm.secondary.meets_limit != exp_meets:
                    metric_failures.append(f"{dm.ad_variant_id}@{sid}: meets_limit={dm.secondary.meets_limit} != expected {exp_meets}")

    # 2. Verify creative recommendations reference real ads/media/timestamps
    for rec in plan.creative_recommendations:
        if rec.ad_variant_id is not None and rec.ad_variant_id not in ads:
            creative_failures.append(f"Creative recommendation references unknown ad {rec.ad_variant_id}")
        if not rec.proposed_change.strip():
            creative_failures.append("Creative recommendation has empty proposed_change")

    # 3. Verify comparisons (analyzed IDs exist at cutoff; proposed have null comparison_id and valid budget math)
    del_ids = [d.delivery_id for d in repo.get_delivery_performance(list(scopes.keys()), as_of=request.as_of)]
    valid_ab = repo.get_completed_ab_tests(del_ids, as_of=request.as_of)

    for cmp in plan.comparisons:
        if cmp.status == "analyzed":
            if not cmp.comparison_id or cmp.comparison_id not in valid_ab:
                comparison_failures.append(f"Analyzed comparison {cmp.comparison_id} not found by {request.as_of}")
            if not cmp.arms or not cmp.finding:
                comparison_failures.append(f"Analyzed comparison {cmp.comparison_id} missing arms or finding")
        elif cmp.status == "proposed":
            if cmp.comparison_id is not None:
                comparison_failures.append(f"Proposed comparison must have comparison_id=null, got {cmp.comparison_id}")
            if not cmp.arms or not cmp.varied or not cmp.held_fixed or not cmp.decision_rule:
                comparison_failures.append("Proposed comparison missing required design fields (arms/varied/held_fixed/decision_rule)")
            if cmp.estimated_cost_usd is not None and cmp.available_for_test_usd is not None:
                exp_fits = cmp.available_for_test_usd >= cmp.estimated_cost_usd - 1e-6
                if cmp.fits_budget != exp_fits:
                    comparison_failures.append(f"Proposed test fits_budget={cmp.fits_budget} != expected {exp_fits}")

    return {
        "metric_verdict": "PASS" if not metric_failures else "FAIL",
        "creative_verdict": "PASS" if not creative_failures else "FAIL",
        "comparison_verdict": "PASS" if not comparison_failures else "FAIL",
        "metric_failures": metric_failures,
        "creative_failures": creative_failures,
        "comparison_failures": comparison_failures,
    }
