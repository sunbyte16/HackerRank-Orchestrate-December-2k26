"""Constrained budget optimization engine using Mixed-Integer Linear Programming (SciPy MILP)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from intelligence.metric_engine import EvaluatedCandidate
from models.schemas import AllocationItem, MarketingRequest, ParsedRequestSpec, ScopeRef


@dataclass
class CandidateRejection:
    ad_id: str
    scope_id: str
    reasons: List[str] = field(default_factory=list)


@dataclass
class OptimizationResult:
    allocations: List[AllocationItem]
    unallocated_budget_usd: float
    selected_candidates: List[EvaluatedCandidate]
    rejected_candidates: List[CandidateRejection]
    notes: List[str] = field(default_factory=list)


def optimize_budget(
    request: MarketingRequest,
    spec: ParsedRequestSpec,
    candidates: List[EvaluatedCandidate],
    trafficking_ineligible: Dict[Tuple[str, str], List[str]],
    budget_tolerance: float = 1e-6,
) -> OptimizationResult:
    """Solve constrained budget allocation over evaluated (ad_id, scope_id) candidates.

    Hard constraints enforced deterministically:
    1. Scope must be eligible (eligible == 1) and have positive max_spend_usd (if specified).
    2. Candidate must not violate creative/trafficking requirements from ad_limits.
    3. Primary outcome must be confirmed and > 0.
    4. If request specifies min_confirmed_outcomes, qualifying_outcomes >= min_confirmed_outcomes.
    5. Secondary metric must be confirmed and strictly satisfy secondary_limit (meets_limit is True).
    6. For net_value, expected net value must be strictly positive (> 0).
    7. Respect per-(ad, scope) ad_limit.max_spend_usd, indivisible block constraints,
       per-scope max_spend_usd (shared across ads in that scope), and total request budget.
    8. Budget invariant: sum(allocations) + unallocated_budget_usd == request.budget_usd.
    """
    budget = max(0.0, float(request.budget_usd))
    eligible_pool: List[Tuple[EvaluatedCandidate, float, float, bool]] = []
    # Tuple: (candidate, max_cap_for_var, objective_value_per_dollar, is_indivisible)
    rejections: List[CandidateRejection] = []
    notes: List[str] = []

    if budget <= budget_tolerance:
        for c in candidates:
            rejections.append(CandidateRejection(c.ad_id, c.scope.scope_id, ["Request budget is $0."]))
        return OptimizationResult(
            allocations=[],
            unallocated_budget_usd=round(budget, 2),
            selected_candidates=[],
            rejected_candidates=rejections,
            notes=["Zero available rollout budget."],
        )

    for c in candidates:
        reasons: List[str] = []
        if c.scope.eligible != 1:
            reasons.append("Scope is not eligible (eligible != 1).")
        scope_cap = c.scope.max_spend_usd if c.scope.max_spend_usd is not None else budget
        if scope_cap <= budget_tolerance:
            reasons.append(f"Scope spend cap is ${scope_cap:g}.")

        key = (c.ad_id, c.scope.scope_id)
        if key in trafficking_ineligible:
            reasons.extend(trafficking_ineligible[key])

        if c.outcome_status != "confirmed" or c.qualifying_outcomes is None or c.qualifying_outcomes <= 0:
            reasons.append(f"Primary outcome status is {c.outcome_status} (count={c.qualifying_outcomes}).")

        if spec.min_confirmed_outcomes is not None and (
            c.qualifying_outcomes is None or c.qualifying_outcomes < spec.min_confirmed_outcomes
        ):
            reasons.append(
                f"Qualifying outcomes ({c.qualifying_outcomes}) below required minimum ({spec.min_confirmed_outcomes})."
            )

        if c.secondary_status != "confirmed":
            reasons.append(f"Secondary metric status is {c.secondary_status} (cannot confirm compliance).")
        elif c.meets_limit is not True:
            reasons.append(
                f"Secondary metric ({c.secondary_value_pct:.2f}%) fails {request.secondary_operator} {request.secondary_limit_pct:g}%."
                if c.secondary_value_pct is not None
                else "Secondary metric fails limit."
            )

        ad_cap = c.ad_limit.max_spend_usd if (c.ad_limit and c.ad_limit.max_spend_usd is not None) else scope_cap
        if ad_cap <= budget_tolerance:
            reasons.append(f"Ad-specific cap is ${ad_cap:g}.")

        is_indiv = bool(c.ad_limit and c.ad_limit.is_indivisible_block)
        indiv_price = (
            c.ad_limit.indivisible_block_price
            if (c.ad_limit and c.ad_limit.indivisible_block_price is not None)
            else ad_cap
        )
        if is_indiv and (indiv_price > budget + budget_tolerance or indiv_price > scope_cap + budget_tolerance):
            reasons.append(f"Indivisible block (${indiv_price:g}) exceeds budget or scope cap.")

        if reasons:
            rejections.append(CandidateRejection(c.ad_id, c.scope.scope_id, reasons))
            continue

        # Compute objective coefficient per dollar
        var_cap = min(budget, scope_cap, ad_cap)
        if c.spend_usd <= 0 or c.qualifying_outcomes is None:
            rejections.append(CandidateRejection(c.ad_id, c.scope.scope_id, ["Zero historical spend."]))
            continue

        outcomes_per_dollar = c.qualifying_outcomes / c.spend_usd
        if request.objective == "net_value":
            if spec.is_full_budget_reservation_mode:
                if c.net_value_projected is None or c.net_value_projected <= 0:
                    rejections.append(
                        CandidateRejection(
                            c.ad_id,
                            c.scope.scope_id,
                            [f"Projected full-budget net value ({c.net_value_projected}) is not positive."],
                        )
                    )
                    continue
                obj_per_dollar = c.net_value_projected / max(1e-9, var_cap)
            else:
                if c.contribution_per_outcome_usd is None:
                    rejections.append(CandidateRejection(c.ad_id, c.scope.scope_id, ["Missing unit contribution value."]))
                    continue
                net_unit = c.contribution_per_outcome_usd - (request.incentive_cost_usd or 0.0)
                net_per_dollar = (outcomes_per_dollar * net_unit) - 1.0
                if net_per_dollar <= 0:
                    rejections.append(
                        CandidateRejection(
                            c.ad_id,
                            c.scope.scope_id,
                            [f"Expected net value per dollar ({net_per_dollar:.3f}) is non-positive."],
                        )
                    )
                    continue
                obj_per_dollar = net_per_dollar
        else:
            # cost_per_outcome or max_confirmed_outcomes -> maximize expected qualifying outcomes
            obj_per_dollar = outcomes_per_dollar

        eligible_pool.append((c, var_cap, obj_per_dollar, is_indiv))

    if not eligible_pool:
        return OptimizationResult(
            allocations=[],
            unallocated_budget_usd=round(budget, 2),
            selected_candidates=[],
            rejected_candidates=rejections,
            notes=["No eligible, compliant candidate supported funding at the cutoff."],
        )

    # Full-budget reservation mode: mutually exclusive choice of at most 1 alternative
    if spec.is_full_budget_reservation_mode:
        best_item = max(
            eligible_pool,
            key=lambda tup: (
                tup[0].net_value_projected if tup[0].net_value_projected is not None else -1e9,
                tup[2],
            ),
        )
        cand, var_cap, _, _ = best_item
        alloc_amt = round(min(budget, var_cap), 2)
        unalloc = round(max(0.0, budget - alloc_amt), 2)
        return OptimizationResult(
            allocations=[AllocationItem(ad_variant_id=cand.ad_id, scope=ScopeRef(scope_id=cand.scope.scope_id), allocation_usd=alloc_amt)],
            unallocated_budget_usd=unalloc,
            selected_candidates=[cand],
            rejected_candidates=rejections,
            notes=[f"Selected mutually exclusive full-budget reservation {cand.ad_id} in {cand.scope.scope_id}."],
        )

    # General MILP: variables are x_0..x_{n-1} (spend in USD) + optional binary y_j for indivisible blocks
    n = len(eligible_pool)
    indiv_indices = [i for i, (_, _, _, is_ind) in enumerate(eligible_pool) if is_ind]
    m = len(indiv_indices)
    total_vars = n + m

    # Minimize -sum(obj_per_dollar_i * x_i)
    c_vec = np.zeros(total_vars, dtype=float)
    lb = np.zeros(total_vars, dtype=float)
    ub = np.zeros(total_vars, dtype=float)
    integrality = np.zeros(total_vars, dtype=int)

    for i, (_, var_cap, obj_coeff, is_ind) in enumerate(eligible_pool):
        c_vec[i] = -float(obj_coeff)
        ub[i] = float(var_cap)
        integrality[i] = 0

    for j, idx in enumerate(indiv_indices):
        col = n + j
        c_vec[col] = 0.0
        lb[col] = 0.0
        ub[col] = 1.0
        integrality[col] = 1

    A_rows: List[np.ndarray] = []
    b_lb: List[float] = []
    b_ub: List[float] = []

    # 1. Total budget constraint: sum(x_i) <= budget
    row_budget = np.zeros(total_vars, dtype=float)
    row_budget[:n] = 1.0
    A_rows.append(row_budget)
    b_lb.append(-np.inf)
    b_ub.append(budget)

    # 2. Scope spend caps: sum_{i in scope} x_i <= scope.max_spend_usd
    scopes_seen: Dict[str, Tuple[float, List[int]]] = {}
    for i, (cand, _, _, _) in enumerate(eligible_pool):
        sid = cand.scope.scope_id
        scap = cand.scope.max_spend_usd if cand.scope.max_spend_usd is not None else budget
        if sid not in scopes_seen:
            scopes_seen[sid] = (scap, [])
        scopes_seen[sid][1].append(i)

    for sid, (scap, idxs) in scopes_seen.items():
        row_s = np.zeros(total_vars, dtype=float)
        for i in idxs:
            row_s[i] = 1.0
        A_rows.append(row_s)
        b_lb.append(-np.inf)
        b_ub.append(float(scap))

    # 3. Indivisible block constraints: x_i - price_i * y_j == 0
    for j, idx in enumerate(indiv_indices):
        cand, var_cap, _, _ = eligible_pool[idx]
        price = (
            cand.ad_limit.indivisible_block_price
            if (cand.ad_limit and cand.ad_limit.indivisible_block_price is not None)
            else var_cap
        )
        row_ind = np.zeros(total_vars, dtype=float)
        row_ind[idx] = 1.0
        row_ind[n + j] = -float(price)
        A_rows.append(row_ind)
        b_lb.append(0.0)
        b_ub.append(0.0)

    A_mat = np.vstack(A_rows)
    constraints = LinearConstraint(A_mat, b_lb, b_ub)
    res = milp(
        c=c_vec,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=constraints,
    )

    if not res.success:
        notes.append(f"MILP solver fallback triggered ({res.message}); using greedy cap-respecting allocation.")
        x_sol = _greedy_fallback(eligible_pool, budget)
    else:
        x_sol = res.x[:n]

    allocations: List[AllocationItem] = []
    selected: List[EvaluatedCandidate] = []
    allocated_sum = 0.0

    # Round cleanly to 2 decimals without exceeding budget or caps
    indexed_vals = [(i, float(x_sol[i])) for i in range(n) if x_sol[i] > 1e-4]
    # Sort descending by objective efficiency so the highest-value placement stays cleanly ordered
    indexed_vals.sort(key=lambda tup: (-eligible_pool[tup[0]][2], -tup[1]))

    for i, raw_amt in indexed_vals:
        cand, var_cap, _, _ = eligible_pool[i]
        amt = round(raw_amt, 2)
        if amt <= 0:
            continue
        # Ensure cumulative sum never exceeds budget
        if allocated_sum + amt > budget + budget_tolerance:
            amt = round(max(0.0, budget - allocated_sum), 2)
        if amt <= 0:
            continue
        allocations.append(
            AllocationItem(
                ad_variant_id=cand.ad_id,
                scope=ScopeRef(scope_id=cand.scope.scope_id),
                allocation_usd=amt,
            )
        )
        selected.append(cand)
        allocated_sum = round(allocated_sum + amt, 2)

    unallocated = round(max(0.0, budget - allocated_sum), 2)
    return OptimizationResult(
        allocations=allocations,
        unallocated_budget_usd=unallocated,
        selected_candidates=selected,
        rejected_candidates=rejections,
        notes=notes,
    )


def _greedy_fallback(
    eligible_pool: List[Tuple[EvaluatedCandidate, float, float, bool]],
    budget: float,
) -> np.ndarray:
    """Deterministic greedy allocator if MILP solver fails."""
    n = len(eligible_pool)
    x = np.zeros(n, dtype=float)
    rem_budget = budget
    scope_rem: Dict[str, float] = {}
    for cand, _, _, _ in eligible_pool:
        sid = cand.scope.scope_id
        if sid not in scope_rem:
            scope_rem[sid] = cand.scope.max_spend_usd if cand.scope.max_spend_usd is not None else budget

    order = sorted(range(n), key=lambda i: -eligible_pool[i][2])
    for i in order:
        cand, var_cap, _, is_ind = eligible_pool[i]
        sid = cand.scope.scope_id
        avail = min(rem_budget, scope_rem[sid], var_cap)
        if is_ind:
            price = (
                cand.ad_limit.indivisible_block_price
                if (cand.ad_limit and cand.ad_limit.indivisible_block_price is not None)
                else var_cap
            )
            if avail + 1e-6 >= price:
                x[i] = price
                rem_budget -= price
                scope_rem[sid] -= price
        elif avail > 1e-4:
            x[i] = avail
            rem_budget -= avail
            scope_rem[sid] -= avail
    return x
