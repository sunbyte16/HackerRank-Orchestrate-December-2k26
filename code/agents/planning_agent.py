"""Agent 8: Campaign Planning Agent — orchestrates all agents, synthesizes rationale, and validates output."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from agents.budget_agent import BudgetOptimizationAgent
from agents.campaign_agent import CampaignIntelligenceAgent
from agents.comparison_agent import ComparisonAnalysisAgent
from agents.creative_agent import CreativeIntelligenceAgent
from agents.performance_agent import PerformanceContext, PerformanceIntelligenceAgent
from agents.request_agent import RequestUnderstandingAgent
from agents.scope_agent import ScopeContext, ScopeEligibilityAgent
from intelligence.budget_optimizer import OptimizationResult
from intelligence.evidence_engine import EvidenceLedger
from intelligence.metric_engine import EvaluatedCandidate, evaluate_secondary_limit
from models.prompts import PLANNING_RATIONALE_SYSTEM
from models.provider import ModelProvider
from models.schemas import (
    CampaignPlan,
    ComparisonEntry,
    CreativeRecommendation,
    MarketingRequest,
    ParsedRequestSpec,
)
from tools.database_tools import DatasetRepository
from tools.validation_tools import validate_budget, validate_constraints, validate_evidence


class CampaignPlanningAgent:
    """End-to-end orchestrator producing a validated CampaignPlan per MarketingRequest."""

    def __init__(
        self,
        repo: DatasetRepository,
        dataset_dir: Path,
        cache_dir: Optional[Path] = None,
        provider: Optional[ModelProvider] = None,
        budget_tolerance: float = 1e-6,
    ) -> None:
        self.repo = repo
        self.provider = provider
        self.budget_tolerance = budget_tolerance

        self.request_agent = RequestUnderstandingAgent(provider=provider)
        self.campaign_agent = CampaignIntelligenceAgent(repo=repo)
        self.scope_agent = ScopeEligibilityAgent(repo=repo)
        self.perf_agent = PerformanceIntelligenceAgent(repo=repo)
        self.creative_agent = CreativeIntelligenceAgent(
            repo=repo, dataset_dir=dataset_dir, cache_dir=cache_dir, provider=provider
        )
        self.comparison_agent = ComparisonAnalysisAgent(repo=repo)
        self.budget_agent = BudgetOptimizationAgent(budget_tolerance=budget_tolerance)

    def run(self, request: MarketingRequest) -> CampaignPlan:
        ledger = EvidenceLedger(case_id=request.case_id, as_of=request.as_of)

        # 1. Request understanding
        spec = self.request_agent.run(request)

        # 2. Campaign brief retrieval
        brief = self.campaign_agent.run(request, ledger)

        # 3. Scope and ad-limit eligibility
        scope_ctx = self.scope_agent.run(request, ledger)

        # 4. Ad catalog loading
        ads_by_id, peer_ads = self.creative_agent.load_catalog(request.campaign_id)

        # 5. Performance evidence retrieval & metric computation
        perf_ctx = self.perf_agent.run(request, spec, scope_ctx, ads_by_id, ledger)

        # 6. Creative & trafficking inspection
        creative_ctx = self.creative_agent.inspect_candidates(
            request, spec, scope_ctx, perf_ctx, ads_by_id, peer_ads, ledger
        )

        # 7. Completed A/B test analysis
        analyzed_tests = self.comparison_agent.run_completed(request, perf_ctx, creative_ctx, ledger)

        # 8. Constrained budget optimization
        opt = self.budget_agent.run(request, spec, perf_ctx, creative_ctx, ledger)

        selected_ad_ids = [a.ad_variant_id for a in opt.allocations]

        # 9. Creative recommendations
        creative_recs = self.creative_agent.build_recommendations(
            request, spec, creative_ctx, perf_ctx, selected_ad_ids, ledger
        )

        # 10. Comparison entries (analyzed + proposed)
        comparisons = self.comparison_agent.build_comparison_entries(
            request=request,
            spec=spec,
            analyzed=analyzed_tests,
            creative_recs=creative_recs,
            scope_ctx=scope_ctx,
            unallocated_budget_usd=opt.unallocated_budget_usd,
            selected_ad_ids=selected_ad_ids,
            perf_ctx=perf_ctx,
        )

        # 11. Decision metrics entries
        decision_metrics = [c.to_decision_metric_entry(request) for c in perf_ctx.candidates]

        # 12. Rationale synthesis
        rationale = self._synthesize_rationale(
            request, spec, scope_ctx, perf_ctx, opt, comparisons, creative_recs
        )

        plan = CampaignPlan(
            case_id=request.case_id,
            allocations=opt.allocations,
            unallocated_budget_usd=opt.unallocated_budget_usd,
            decision_metrics=decision_metrics,
            creative_recommendations=creative_recs,
            comparisons=comparisons,
            evidence_refs=ledger.to_evidence_refs(),
            rationale=rationale,
        )

        # 13. Deterministic self-validation
        val_errors = []
        val_errors.extend(validate_budget(plan, request, tolerance=self.budget_tolerance))
        val_errors.extend(
            validate_constraints(
                plan,
                scopes_by_id=scope_ctx.scopes_by_id,
                ad_limits_map=scope_ctx.ad_limits_map,
                candidates_map=perf_ctx.candidates_map,
                trafficking_ineligible=creative_ctx.trafficking_ineligible,
                tolerance=self.budget_tolerance,
            )
        )
        val_errors.extend(validate_evidence(plan, ledger.known_source_ids))

        plan.trace = {
            "case_id": request.case_id,
            "campaign_id": request.campaign_id,
            "as_of": request.as_of,
            "brief_file": brief.filename if brief else None,
            "eligible_scope_ids": [s.scope_id for s in scope_ctx.eligible_scopes],
            "ineligible_scope_ids": [s.scope_id for s in scope_ctx.ineligible_scopes],
            "trafficking_ineligible": {f"{k[0]}@{k[1]}": v for k, v in creative_ctx.trafficking_ineligible.items()},
            "rejected_candidates": [{"ad_id": r.ad_id, "scope_id": r.scope_id, "reasons": r.reasons} for r in opt.rejected_candidates],
            "validation_errors": val_errors,
            "known_source_ids_count": len(ledger.known_source_ids),
        }
        return plan

    def _deterministic_rationale(
        self,
        request: MarketingRequest,
        spec: ParsedRequestSpec,
        scope_ctx: ScopeContext,
        perf_ctx: PerformanceContext,
        opt: OptimizationResult,
        comparisons: List[ComparisonEntry],
        creative_recs: List[CreativeRecommendation],
    ) -> str:
        parts: List[str] = []

        if opt.allocations:
            alloc_strs = []
            for a, cand in zip(opt.allocations, opt.selected_candidates):
                loc = cand.scope.region or cand.scope.country
                if request.objective == "cost_per_outcome" and cand.primary_value is not None:
                    m_txt = f"${cand.primary_value:.2f}/outcome"
                elif request.objective == "net_value" and cand.net_value_projected is not None:
                    m_txt = f"projected net ${cand.net_value_projected:.2f}"
                elif request.objective == "net_value" and cand.net_value_observed is not None:
                    m_txt = f"observed net ${cand.net_value_observed:.2f}"
                elif cand.qualifying_outcomes is not None:
                    m_txt = f"{cand.qualifying_outcomes} confirmed outcomes"
                else:
                    m_txt = ""
                sec_txt = (
                    f"{cand.secondary_value_pct:.2f}% ({cand.secondary_numerator}/{cand.secondary_denominator})"
                    if cand.secondary_value_pct is not None
                    else cand.secondary_status
                )
                alloc_strs.append(f"Fund {a.ad_variant_id} in {loc} ({a.scope.scope_id}) at ${a.allocation_usd:g} ({m_txt}; {request.secondary_metric} {sec_txt})")
            parts.append("; ".join(alloc_strs) + ".")
        elif request.budget_usd <= 0:
            parts.append(
                f"Rollout budget is $0 at {request.as_of}; no new rollout allocation is made (propose follow-up creative test if warranted)."
            )
        else:
            rej_summary = ""
            if opt.rejected_candidates:
                top_r = opt.rejected_candidates[0]
                rej_summary = f" (e.g., {top_r.ad_id}@{top_r.scope_id}: {'; '.join(top_r.reasons[:2])})"
            parts.append(
                f"For {request.case_id} (cutoff {request.as_of}), hold the ${request.budget_usd:g} budget unallocated because no eligible placement meets all outcome, secondary limit ({request.secondary_operator} {request.secondary_limit_pct:g}%), and trafficking requirements{rej_summary}."
            )

        # Special question-specific quantitative details
        if "report_claims_per_100_spend" in spec.special_instructions and opt.selected_candidates:
            c_strs = []
            for cand in opt.selected_candidates:
                if cand.qualifying_outcomes is not None and cand.spend_usd > 0:
                    per_100 = (cand.qualifying_outcomes / cand.spend_usd) * 100.0
                    c_strs.append(f"{cand.ad_id} ({cand.scope.region or cand.scope.country}): {per_100:.2f} claims/$100")
            if c_strs:
                parts.append("Observed efficiency: " + ", ".join(c_strs) + ".")

        if "sensitivity_stress_test" in spec.special_instructions and opt.selected_candidates:
            c0 = opt.selected_candidates[0]
            if c0.secondary_numerator is not None and c0.secondary_denominator:
                if "fewer project" in request.question.lower():
                    stressed = ((c0.secondary_numerator - 1) / c0.secondary_denominator) * 100.0
                else:
                    stressed = ((c0.secondary_numerator + 1) / c0.secondary_denominator) * 100.0
                ok_s = evaluate_secondary_limit(stressed, request.secondary_operator, request.secondary_limit_pct)
                parts.append(
                    f"Stress test on {c0.ad_id}: shifted rate is {stressed:.2f}% ({'passes' if ok_s else 'fails'} {request.secondary_operator} {request.secondary_limit_pct:g}%)."
                )

        if "report_secondary_margin" in spec.special_instructions and opt.selected_candidates:
            margins = []
            for cand in opt.selected_candidates:
                if cand.secondary_value_pct is not None:
                    diff = abs(request.secondary_limit_pct - cand.secondary_value_pct)
                    margins.append(f"{cand.ad_id}: {diff:.2f} pp margin")
            if margins:
                parts.append("Secondary limit margin: " + ", ".join(margins) + ".")

        # Reference deliveries / peer benchmarks
        for did, info in perf_ctx.referenced_deliveries.items():
            parts.append(f"Reference {did}: {info['benchmark_notes']}.")

        # Pending or failed high-volume alternatives
        pending_cands = [
            c for c in perf_ctx.candidates
            if c.secondary_status == "pending" and c.scope.max_spend_usd != 0
        ]
        if pending_cands:
            p0 = pending_cands[0]
            exp = f" (expected {p0.secondary_settles_on})" if p0.secondary_settles_on else ""
            parts.append(f"Pending secondary report for {p0.ad_id} in {p0.scope.region or p0.scope.country}{exp} cannot justify booking before {request.as_of}.")

        # Proposed test cost / feasibility summary
        for cmp in comparisons:
            if cmp.status == "proposed" and cmp.estimated_cost_usd is not None:
                fit_txt = "fits" if cmp.fits_budget else "falls short of"
                dl_txt = ""
                if cmp.fits_deadline is not None:
                    dl_txt = f" Deadline check: {'fits' if cmp.fits_deadline else 'misses'} target date."
                parts.append(
                    f"Proposed test costs ${cmp.estimated_cost_usd:g} vs ${cmp.available_for_test_usd:g} remaining after rollout ({fit_txt} budget).{dl_txt}"
                )

        if opt.unallocated_budget_usd > 0 and opt.allocations:
            parts.append(f"Leave ${opt.unallocated_budget_usd:g} unallocated after respecting scope and ad caps.")

        return " ".join(parts)

    def _synthesize_rationale(
        self,
        request: MarketingRequest,
        spec: ParsedRequestSpec,
        scope_ctx: ScopeContext,
        perf_ctx: PerformanceContext,
        opt: OptimizationResult,
        comparisons: List[ComparisonEntry],
        creative_recs: List[CreativeRecommendation],
    ) -> str:
        det_rationale = self._deterministic_rationale(
            request, spec, scope_ctx, perf_ctx, opt, comparisons, creative_recs
        )
        if not self.provider or not self.provider.is_llm_available:
            return det_rationale

        alloc_summary = [a.model_dump() for a in opt.allocations]
        prompt = (
            f"Question: {request.question}\n"
            f"Budget: ${request.budget_usd:g} | Cutoff: {request.as_of} | Objective: {request.objective} | "
            f"Secondary: {request.secondary_metric} {request.secondary_operator} {request.secondary_limit_pct:g}%\n"
            f"Selected allocations: {alloc_summary} | Unallocated: ${opt.unallocated_budget_usd:g}\n"
            f"Verified numeric summary: {det_rationale}\n"
            f"Comparisons: {[c.model_dump() for c in comparisons]}\n"
            f"Creative recs: {[r.model_dump() for r in creative_recs]}\n"
            "Write a concise 2-4 sentence rationale answering the client's question using ONLY the verified facts above."
        )
        resp = self.provider.generate(
            role="campaign_planner",
            system_prompt=PLANNING_RATIONALE_SYSTEM,
            user_prompt=prompt,
            expect_json=True,
        )
        if resp and isinstance(resp.parsed_json, dict) and resp.parsed_json.get("rationale"):
            return str(resp.parsed_json["rationale"]).strip()
        return det_rationale
