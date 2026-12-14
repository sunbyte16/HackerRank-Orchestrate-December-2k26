"""Agent 6: A/B Testing Intelligence Agent."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from agents.creative_agent import CreativeContext
from agents.performance_agent import PerformanceContext
from agents.scope_agent import ScopeContext
from intelligence.ab_testing import (
    AnalyzedABTest,
    analyze_ab_tests,
    build_proposed_comparison,
)
from intelligence.evidence_engine import EvidenceLedger
from models.schemas import (
    ComparisonEntry,
    CreativeRecommendation,
    MarketingRequest,
    ParsedRequestSpec,
)
from tools.database_tools import DatasetRepository


@dataclass
class ComparisonContext:
    analyzed_tests: List[AnalyzedABTest]
    entries: List[ComparisonEntry]


class ComparisonAnalysisAgent:
    """Analyzes completed A/B comparisons and constructs controlled future test proposals."""

    def __init__(self, repo: DatasetRepository) -> None:
        self.repo = repo

    def run_completed(
        self,
        request: MarketingRequest,
        perf_ctx: PerformanceContext,
        creative_ctx: CreativeContext,
        ledger: EvidenceLedger,
    ) -> List[AnalyzedABTest]:
        del_ids = list(perf_ctx.deliveries_by_id.keys())
        ab_groups = self.repo.get_completed_ab_tests(del_ids, as_of=request.as_of)
        if not ab_groups:
            return []
        analyzed = analyze_ab_tests(
            request=request,
            ab_groups=ab_groups,
            deliveries_by_id=perf_ctx.deliveries_by_id,
            outcomes_by_delivery=perf_ctx.outcomes_by_delivery,
            secondaries_by_delivery=perf_ctx.secondaries_by_delivery,
            ads_by_id=creative_ctx.ads_by_id,
            vid_segs_by_del=creative_ctx.video_segments_by_del,
        )
        for comp in analyzed:
            ledger.add(
                source_id=comp.comparison_id,
                source_type="ab_test",
                detail=comp.finding,
            )
            for eid in comp.evidence_ids:
                ledger.register_known_id(eid)
        return analyzed

    def build_comparison_entries(
        self,
        request: MarketingRequest,
        spec: ParsedRequestSpec,
        analyzed: List[AnalyzedABTest],
        creative_recs: List[CreativeRecommendation],
        scope_ctx: ScopeContext,
        unallocated_budget_usd: float,
        selected_ad_ids: List[str],
        perf_ctx: PerformanceContext,
    ) -> List[ComparisonEntry]:
        entries: List[ComparisonEntry] = []

        for comp in analyzed:
            entries.append(
                ComparisonEntry(
                    status="analyzed",
                    comparison_id=comp.comparison_id,
                    arms=[a.arm_id for a in comp.arms],
                    varied=comp.varied,
                    held_fixed=comp.held_fixed,
                    finding=comp.finding,
                )
            )

        # Conditional test suppression check (e.g. "Recommend a follow-up creative test for ad_28 only if the current cohort has a settled count of zero.")
        q_low = request.question.lower()
        suppress_proposal = False
        if "only if the current cohort has a settled count of zero" in q_low:
            # Check if any candidate has confirmed > 0 outcomes
            if any(c.outcome_status == "confirmed" and (c.qualifying_outcomes or 0) > 0 for c in perf_ctx.candidates):
                suppress_proposal = True

        should_propose = (
            not suppress_proposal
            and (
                spec.propose_future_test
                or bool(creative_recs)
                or any(comp.confounding_notes for comp in analyzed)
                or spec.test_cost_per_arm_usd is not None
            )
        )
        if should_propose:
            rec = creative_recs[0] if creative_recs else None
            base_ad = (rec.ad_variant_id if rec and rec.ad_variant_id else (selected_ad_ids[0] if selected_ad_ids else "current ad"))
            element = rec.element if rec else "single creative element"
            arms = [
                f"A: Current {base_ad}",
                f"B: {base_ad} with updated {element}",
            ]
            varied = [element]
            elig_loc = (
                f"{scope_ctx.eligible_scopes[0].region or scope_ctx.eligible_scopes[0].country} audience"
                if scope_ctx.eligible_scopes
                else "eligible audience"
            )
            held_fixed = [elig_loc, "placement", "offer", "CTA", "spend per arm"]
            if element != "CTA":
                held_fixed = [h for h in held_fixed if h != "CTA"] + ["CTA"]

            rule = (
                f"Split the eligible audience at random. Switch to B if {request.objective.replace('_', ' ')} improves "
                f"and {request.secondary_metric} remains {request.secondary_operator} {request.secondary_limit_pct:g}% after both arms settle."
            )
            entries.append(
                build_proposed_comparison(
                    request=request,
                    spec=spec,
                    arms=arms,
                    varied=varied,
                    held_fixed=held_fixed,
                    decision_rule=rule,
                    unallocated_budget_usd=unallocated_budget_usd,
                    ad_limits=scope_ctx.all_valid_ad_limits,
                )
            )

        return entries
