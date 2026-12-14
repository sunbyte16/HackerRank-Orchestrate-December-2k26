"""Agent 7: Budget Optimization Agent."""

from __future__ import annotations

from agents.creative_agent import CreativeContext
from agents.performance_agent import PerformanceContext
from intelligence.budget_optimizer import OptimizationResult, optimize_budget
from intelligence.evidence_engine import EvidenceLedger
from models.schemas import MarketingRequest, ParsedRequestSpec


class BudgetOptimizationAgent:
    """Executes constrained optimization over eligible, compliant (ad, scope) placements."""

    def __init__(self, budget_tolerance: float = 1e-6) -> None:
        self.budget_tolerance = budget_tolerance

    def run(
        self,
        request: MarketingRequest,
        spec: ParsedRequestSpec,
        perf_ctx: PerformanceContext,
        creative_ctx: CreativeContext,
        ledger: EvidenceLedger,
    ) -> OptimizationResult:
        opt = optimize_budget(
            request=request,
            spec=spec,
            candidates=perf_ctx.candidates,
            trafficking_ineligible=creative_ctx.trafficking_ineligible,
            budget_tolerance=self.budget_tolerance,
        )
        for cand in opt.selected_candidates:
            loc = cand.scope.region or cand.scope.country
            for d in cand.deliveries:
                ledger.add(
                    source_id=d.delivery_id,
                    source_type="delivery",
                    detail=f"{cand.ad_id} ran in {loc} on {d.delivery_date} and spent ${d.spend_usd:g} ({d.impressions} impressions, {d.clicks} clicks).",
                    reported_on=d.delivery_date,
                    ad_id=cand.ad_id,
                    scope_id=cand.scope.scope_id,
                )
            if cand.ad_limit:
                ledger.add(
                    source_id=cand.ad_limit.limit_id,
                    source_type="ad_limit",
                    detail=cand.ad_limit.reason,
                    reported_on=cand.ad_limit.reported_on,
                    ad_id=cand.ad_id,
                    scope_id=cand.scope.scope_id,
                )
        return opt
