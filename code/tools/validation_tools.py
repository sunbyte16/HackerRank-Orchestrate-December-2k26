"""Deterministic validation tools for budget reconciliation, constraints, and evidence citations."""

from __future__ import annotations

from typing import Dict, List, Set, Tuple

from intelligence.metric_engine import EvaluatedCandidate
from models.schemas import AdLimit, CampaignPlan, CaseScope, MarketingRequest


def validate_budget(plan: CampaignPlan, request: MarketingRequest, tolerance: float = 1e-6) -> List[str]:
    """Verify total allocated + unallocated == request.budget_usd and no negative values."""
    errors: List[str] = []
    if plan.unallocated_budget_usd < -tolerance:
        errors.append(f"Negative unallocated_budget_usd: {plan.unallocated_budget_usd}")
    total_alloc = 0.0
    for alloc in plan.allocations:
        if alloc.allocation_usd < -tolerance:
            errors.append(f"Negative allocation for {alloc.ad_variant_id}: {alloc.allocation_usd}")
        total_alloc += alloc.allocation_usd
    if total_alloc > request.budget_usd + tolerance:
        errors.append(f"Allocated total {total_alloc} exceeds budget {request.budget_usd}")
    if abs((total_alloc + plan.unallocated_budget_usd) - request.budget_usd) > 0.02:
        errors.append(
            f"Budget mismatch: alloc({total_alloc}) + unalloc({plan.unallocated_budget_usd}) != budget({request.budget_usd})"
        )
    return errors


def validate_constraints(
    plan: CampaignPlan,
    scopes_by_id: Dict[str, CaseScope],
    ad_limits_map: Dict[Tuple[str, str], AdLimit],
    candidates_map: Dict[Tuple[str, str], EvaluatedCandidate],
    trafficking_ineligible: Dict[Tuple[str, str], List[str]],
    tolerance: float = 1e-6,
) -> List[str]:
    """Verify scope eligibility, scope caps, ad caps, secondary limits, and trafficking eligibility."""
    errors: List[str] = []
    scope_totals: Dict[str, float] = {}

    for alloc in plan.allocations:
        sid = alloc.scope.scope_id
        aid = alloc.ad_variant_id
        scope = scopes_by_id.get(sid)
        if scope is None:
            errors.append(f"Allocated unknown scope {sid}")
            continue
        if scope.eligible != 1:
            errors.append(f"Allocated ineligible scope {sid} (eligible={scope.eligible})")
        scope_totals[sid] = scope_totals.get(sid, 0.0) + alloc.allocation_usd

        key = (aid, sid)
        if key in trafficking_ineligible:
            errors.append(f"Allocated trafficking-ineligible {key}: {trafficking_ineligible[key]}")
        lim = ad_limits_map.get(key)
        if lim and lim.max_spend_usd is not None and alloc.allocation_usd > lim.max_spend_usd + tolerance:
            errors.append(f"Allocation {alloc.allocation_usd} for {key} exceeds ad_limit {lim.max_spend_usd}")
        if lim and lim.is_indivisible_block and lim.indivisible_block_price is not None:
            if alloc.allocation_usd > tolerance and abs(alloc.allocation_usd - lim.indivisible_block_price) > 0.02:
                errors.append(
                    f"Partial allocation {alloc.allocation_usd} for indivisible block {key} (${lim.indivisible_block_price})"
                )

        cand = candidates_map.get(key)
        if cand is None:
            errors.append(f"Allocated {key} with no evaluated historical candidate")
        else:
            if cand.outcome_status != "confirmed":
                errors.append(f"Allocated {key} with unconfirmed outcome status ({cand.outcome_status})")
            if cand.secondary_status != "confirmed" or cand.meets_limit is not True:
                errors.append(
                    f"Allocated {key} without confirmed secondary limit pass (status={cand.secondary_status}, meets={cand.meets_limit})"
                )

    for sid, tot in scope_totals.items():
        scope = scopes_by_id.get(sid)
        if scope and scope.max_spend_usd is not None and tot > scope.max_spend_usd + tolerance:
            errors.append(f"Scope {sid} total allocation {tot} exceeds scope cap {scope.max_spend_usd}")

    return errors


def validate_evidence(plan: CampaignPlan, known_source_ids: Set[str]) -> List[str]:
    """Verify every cited source_id in evidence_refs belongs to retrieved records."""
    errors: List[str] = []
    if not plan.evidence_refs:
        errors.append("No evidence_refs cited.")
        return errors
    for ref in plan.evidence_refs:
        if not ref.source_id or not ref.detail:
            errors.append(f"Incomplete evidence_ref: {ref}")
        elif ref.source_id not in known_source_ids:
            errors.append(f"Unverified/unknown source_id cited: {ref.source_id}")
    return errors
