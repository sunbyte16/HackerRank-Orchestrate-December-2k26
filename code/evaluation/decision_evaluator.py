"""Independent Budget, Eligibility, and Secondary-Constraint Decision Evaluator."""

from __future__ import annotations

from typing import Any, Dict, List

from models.schemas import CampaignPlan, MarketingRequest
from tools.database_tools import DatasetRepository


def evaluate_decision(
    plan: CampaignPlan,
    request: MarketingRequest,
    repo: DatasetRepository,
) -> Dict[str, Any]:
    """Independently verify budget reconciliation, scope eligibility, caps, and secondary limits."""
    failures: List[str] = []

    scopes = {s.scope_id: s for s in repo.get_case_scopes(request.case_id)}
    scope_ids = list(scopes.keys())
    limits = {(l.scope_id, l.ad_id): l for l in repo.get_ad_limits(scope_ids, as_of=request.as_of, latest_only=True)}
    dm_map = {(dm.ad_variant_id, dm.scope.scope_id): dm for dm in plan.decision_metrics}

    total_alloc = 0.0
    scope_totals: Dict[str, float] = {}

    for alloc in plan.allocations:
        sid = alloc.scope.scope_id
        aid = alloc.ad_variant_id
        amt = alloc.allocation_usd
        if amt <= 0:
            failures.append(f"Non-positive allocation {amt} for {aid}@{sid}")
        total_alloc += amt
        scope_totals[sid] = scope_totals.get(sid, 0.0) + amt

        sc = scopes.get(sid)
        if sc is None or sc.eligible != 1:
            failures.append(f"Ineligible scope funded: {sid}")

        lim = limits.get((sid, aid))
        if lim is not None:
            if lim.max_spend_usd is not None and amt > lim.max_spend_usd + 1e-6:
                failures.append(f"Allocation {amt} exceeds ad_limit {lim.max_spend_usd} for {aid}@{sid}")
            if lim.is_indivisible_block and lim.indivisible_block_price is not None:
                if abs(amt - lim.indivisible_block_price) > 0.02:
                    failures.append(f"Indivisible block violated for {aid}@{sid}: {amt} != {lim.indivisible_block_price}")

        dm = dm_map.get((aid, sid))
        if dm is None:
            failures.append(f"Allocated {aid}@{sid} has no entry in decision_metrics_json")
        else:
            if dm.primary.status != "confirmed":
                failures.append(f"Allocated {aid}@{sid} without confirmed primary metric ({dm.primary.status})")
            if dm.secondary.status != "confirmed" or dm.secondary.meets_limit is not True:
                failures.append(
                    f"Allocated {aid}@{sid} violates or fails to confirm secondary limit (status={dm.secondary.status}, meets={dm.secondary.meets_limit})"
                )

    for sid, stot in scope_totals.items():
        sc = scopes.get(sid)
        if sc and sc.max_spend_usd is not None and stot > sc.max_spend_usd + 1e-6:
            failures.append(f"Scope {sid} allocation {stot} exceeds scope cap {sc.max_spend_usd}")

    if plan.unallocated_budget_usd < -1e-6:
        failures.append(f"Negative unallocated budget {plan.unallocated_budget_usd}")
    if abs((total_alloc + plan.unallocated_budget_usd) - request.budget_usd) > 0.02:
        failures.append(
            f"Budget reconciliation failed: {total_alloc} + {plan.unallocated_budget_usd} != {request.budget_usd}"
        )

    return {"verdict": "PASS" if not failures else "FAIL", "failures": failures}
