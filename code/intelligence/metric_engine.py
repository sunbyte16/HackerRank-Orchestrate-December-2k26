"""Primary and secondary metric calculation, snapshot reconciliation, and limit checking."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from models.schemas import (
    AdLimit,
    CaseScope,
    DecisionMetricEntry,
    DeliveryRecord,
    MarketingRequest,
    OutcomeReport,
    ParsedRequestSpec,
    PrimaryMetricDetail,
    ScopeRef,
    SecondaryMetricDetail,
    SecondaryReport,
)


PROVISIONAL_MARKERS = (
    "operational dashboard export",
    "dashboard placeholder",
    "provisional browser-session",
    "provisional",
    "includes repeated household submissions and pending model checks",
    "previews and migrated drafts may appear more than once",
)


def is_provisional_outcome_report(report: OutcomeReport) -> bool:
    """Return True if an outcome report is an operational/provisional export rather than signed."""
    if report.stage != "outcome":
        return True
    md = (report.measurement_definition or "").lower()
    if any(marker in md for marker in PROVISIONAL_MARKERS):
        return True
    return False


def select_best_outcome_report(
    reports: List[OutcomeReport],
    success_event: str,
    as_of: str,
) -> Tuple[Optional[OutcomeReport], List[OutcomeReport]]:
    """Select the authoritative outcome report at or before as_of for success_event.

    Rules:
    - Filter reported_on <= as_of and event == success_event and stage == 'outcome'.
    - Exclude operational/provisional dashboard exports if any signed/non-provisional
      report exists (or mark provisional if only provisional exists, though in practice
      signed reports precede or supersede operational exports).
    - Pick the latest reported_on <= as_of (tie-break by report_id).
    """
    relevant = [
        r for r in reports
        if r.reported_on <= as_of and r.event == success_event and r.stage == "outcome"
    ]
    if not relevant:
        return None, []
    non_prov = [r for r in relevant if not is_provisional_outcome_report(r)]
    pool = non_prov if non_prov else relevant
    pool_sorted = sorted(pool, key=lambda x: (x.reported_on, x.report_id))
    return pool_sorted[-1], relevant


def select_best_secondary_report(
    reports: List[SecondaryReport],
    secondary_metric: str,
    as_of: str,
) -> Optional[SecondaryReport]:
    """Select the latest secondary metric report at or before as_of."""
    relevant = [
        r for r in reports
        if r.reported_on <= as_of and r.metric == secondary_metric
    ]
    if not relevant:
        return None
    relevant_sorted = sorted(relevant, key=lambda x: (x.reported_on, x.report_id))
    return relevant_sorted[-1]


def evaluate_secondary_limit(
    value_pct: Optional[float],
    operator: str,
    limit_pct: float,
) -> Optional[bool]:
    """Evaluate secondary constraint strictly without rounding away violations."""
    if value_pct is None:
        return None
    if operator == "<=":
        return value_pct <= limit_pct + 1e-9
    if operator == "<":
        return value_pct < limit_pct - 1e-9
    if operator == ">=":
        return value_pct >= limit_pct - 1e-9
    if operator == ">":
        return value_pct > limit_pct + 1e-9
    if operator == "==":
        return abs(value_pct - limit_pct) < 1e-9
    raise ValueError(f"Unsupported secondary operator: {operator}")


@dataclass
class EvaluatedCandidate:
    """Complete metric evaluation for a (ad_id, scope_id) pair across its delivery/deliveries."""

    ad_id: str
    scope: CaseScope
    deliveries: List[DeliveryRecord]
    spend_usd: float
    qualifying_outcomes: Optional[int]
    outcome_status: str
    outcome_report_ids: List[str] = field(default_factory=list)
    outcome_notes: List[str] = field(default_factory=list)
    secondary_value_pct: Optional[float] = None
    secondary_numerator: Optional[int] = None
    secondary_denominator: Optional[int] = None
    secondary_status: str = "unavailable"
    secondary_report_ids: List[str] = field(default_factory=list)
    secondary_settles_on: Optional[str] = None
    secondary_window_days: Optional[int] = None
    meets_limit: Optional[bool] = None
    primary_name: str = ""
    primary_value: Optional[float] = None
    primary_unit: str = "USD"
    primary_status: str = "unavailable"
    efficiency_per_dollar: Optional[float] = None
    net_value_observed: Optional[float] = None
    net_value_projected: Optional[float] = None
    projected_outcomes_at_budget: Optional[int] = None
    contribution_per_outcome_usd: Optional[float] = None
    ad_limit: Optional[AdLimit] = None
    funnel_counts: Dict[str, int] = field(default_factory=dict)

    def to_decision_metric_entry(self, request: MarketingRequest) -> DecisionMetricEntry:
        return DecisionMetricEntry(
            ad_variant_id=self.ad_id,
            scope=ScopeRef(scope_id=self.scope.scope_id),
            spend_usd=round(self.spend_usd, 2),
            qualifying_outcomes=self.qualifying_outcomes,
            primary=PrimaryMetricDetail(
                name=self.primary_name,
                value=round(self.primary_value, 2) if self.primary_value is not None else None,
                unit=self.primary_unit,
                status=self.primary_status,  # type: ignore[arg-type]
            ),
            secondary=SecondaryMetricDetail(
                name=request.secondary_metric,
                value=round(self.secondary_value_pct, 2) if self.secondary_value_pct is not None else None,
                unit="percent",
                status=self.secondary_status,  # type: ignore[arg-type]
                operator=request.secondary_operator,
                limit=request.secondary_limit_pct,
                meets_limit=self.meets_limit,
                numerator=self.secondary_numerator,
                denominator=self.secondary_denominator,
            ),
        )


def compute_candidate_metrics(
    request: MarketingRequest,
    spec: ParsedRequestSpec,
    scope: CaseScope,
    ad_id: str,
    deliveries: List[DeliveryRecord],
    outcomes_by_delivery: Dict[str, List[OutcomeReport]],
    secondaries_by_delivery: Dict[str, List[SecondaryReport]],
    ad_limit: Optional[AdLimit] = None,
    allow_pooling: bool = True,
) -> EvaluatedCandidate:
    """Compute primary and secondary metrics for an (ad_id, scope_id) group."""
    # If multiple deliveries exist for the same (scope_id, ad_id) and pooling isn't blocked,
    # sum spend/outcomes/numerators/denominators; otherwise evaluate only if poolable.
    total_spend = sum(d.spend_usd for d in deliveries)
    total_outcomes = 0
    any_pending_outcome = False
    any_missing_outcome = False
    any_provisional_only = False
    out_ids: List[str] = []
    out_notes: List[str] = []
    funnel_counts: Dict[str, int] = {}

    for d in deliveries:
        d_outs = [r for r in outcomes_by_delivery.get(d.delivery_id, []) if r.reported_on <= request.as_of]
        for r in d_outs:
            if r.stage == "funnel" and r.count is not None:
                funnel_counts[r.event] = funnel_counts.get(r.event, 0) + r.count
        best, _ = select_best_outcome_report(d_outs, request.success_event, request.as_of)
        if best is None:
            any_missing_outcome = True
        else:
            out_ids.append(best.report_id)
            if best.measurement_definition:
                out_notes.append(best.measurement_definition)
            if is_provisional_outcome_report(best):
                any_provisional_only = True
            if best.count is None:
                any_pending_outcome = True
                if best.settles_on:
                    out_notes.append(f"Expected {best.settles_on}")
            else:
                total_outcomes += best.count

    if any_pending_outcome:
        outcome_status = "pending"
        q_outcomes: Optional[int] = None
    elif any_missing_outcome or any_provisional_only or not deliveries:
        outcome_status = "unavailable"
        q_outcomes = None
    else:
        outcome_status = "confirmed"
        q_outcomes = total_outcomes

    # Secondary metric calculation
    tot_num = 0
    tot_den = 0
    any_sec_pending = False
    any_sec_missing = False
    sec_ids: List[str] = []
    sec_settles: Optional[str] = None
    sec_window: Optional[int] = None

    for d in deliveries:
        d_secs = [r for r in secondaries_by_delivery.get(d.delivery_id, []) if r.reported_on <= request.as_of]
        best_sec = select_best_secondary_report(d_secs, request.secondary_metric, request.as_of)
        if best_sec is None:
            any_sec_missing = True
        else:
            sec_ids.append(best_sec.report_id)
            sec_window = best_sec.window_days
            if best_sec.numerator is None:
                any_sec_pending = True
                sec_settles = best_sec.settles_on
            elif best_sec.denominator is None or best_sec.denominator == 0:
                any_sec_missing = True
            else:
                tot_num += best_sec.numerator
                tot_den += best_sec.denominator

    if any_sec_pending:
        sec_status = "pending"
        sec_val = None
        meets = None
        sec_num_out: Optional[int] = None
        sec_den_out: Optional[int] = tot_den if tot_den > 0 else None
    elif any_sec_missing or tot_den == 0 or not deliveries:
        sec_status = "unavailable"
        sec_val = None
        meets = None
        sec_num_out = None
        sec_den_out = None
    else:
        sec_status = "confirmed"
        # Exact unrounded value for strict limit check
        raw_pct = (tot_num / tot_den) * 100.0
        sec_val = raw_pct
        meets = evaluate_secondary_limit(raw_pct, request.secondary_operator, request.secondary_limit_pct)
        sec_num_out = tot_num
        sec_den_out = tot_den

    # Primary metric calculation
    contrib_per_outcome: Optional[float] = None
    if ad_limit and ad_limit.signed_contribution_per_outcome is not None:
        contrib_per_outcome = ad_limit.signed_contribution_per_outcome
    elif ad_id in spec.per_ad_contributions:
        contrib_per_outcome = spec.per_ad_contributions[ad_id]
    elif request.outcome_value_usd is not None:
        contrib_per_outcome = request.outcome_value_usd

    incentive = request.incentive_cost_usd or 0.0
    net_unit_val = (contrib_per_outcome - incentive) if contrib_per_outcome is not None else None

    primary_name = request.objective
    primary_unit = "USD"
    primary_val: Optional[float] = None
    primary_status = outcome_status
    eff_per_dollar: Optional[float] = None
    net_obs: Optional[float] = None
    net_proj: Optional[float] = None
    proj_outcomes: Optional[int] = None

    if outcome_status == "confirmed" and q_outcomes is not None:
        if total_spend > 0:
            eff_per_dollar = q_outcomes / total_spend
        if request.objective == "cost_per_outcome":
            primary_name = "cost_per_outcome"
            primary_unit = "USD"
            if q_outcomes > 0:
                primary_val = total_spend / q_outcomes
            else:
                primary_val = None
                primary_status = "unavailable"
        elif request.objective == "max_confirmed_outcomes":
            primary_name = "max_confirmed_outcomes"
            primary_unit = "count"
            primary_val = float(q_outcomes)
        elif request.objective == "net_value":
            primary_name = "net_value"
            primary_unit = "USD"
            if net_unit_val is not None:
                net_obs = (q_outcomes * net_unit_val) - total_spend
                primary_val = net_obs
                # Full-budget reservation projection rule if applicable
                if spec.is_full_budget_reservation_mode and total_spend > 0:
                    res_price = (
                        ad_limit.indivisible_block_price
                        if ad_limit and ad_limit.indivisible_block_price is not None
                        else (ad_limit.max_spend_usd if ad_limit and ad_limit.max_spend_usd is not None else request.budget_usd)
                    )
                    proj_outcomes = math.floor(res_price * (q_outcomes / total_spend))
                    net_proj = (proj_outcomes * net_unit_val) - res_price
            else:
                primary_val = None
                primary_status = "unavailable"

    return EvaluatedCandidate(
        ad_id=ad_id,
        scope=scope,
        deliveries=deliveries,
        spend_usd=total_spend,
        qualifying_outcomes=q_outcomes,
        outcome_status=outcome_status,
        outcome_report_ids=out_ids,
        outcome_notes=out_notes,
        secondary_value_pct=sec_val,
        secondary_numerator=sec_num_out,
        secondary_denominator=sec_den_out,
        secondary_status=sec_status,
        secondary_report_ids=sec_ids,
        secondary_settles_on=sec_settles,
        secondary_window_days=sec_window,
        meets_limit=meets,
        primary_name=primary_name,
        primary_value=primary_val,
        primary_unit=primary_unit,
        primary_status=primary_status,
        efficiency_per_dollar=eff_per_dollar,
        net_value_observed=net_obs,
        net_value_projected=net_proj,
        projected_outcomes_at_budget=proj_outcomes,
        contribution_per_outcome_usd=contrib_per_outcome,
        ad_limit=ad_limit,
        funnel_counts=funnel_counts,
    )
