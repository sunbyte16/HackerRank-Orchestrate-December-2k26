"""Agent 3: Performance Intelligence Agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from agents.scope_agent import ScopeContext
from intelligence.evidence_engine import EvidenceLedger
from intelligence.metric_engine import (
    EvaluatedCandidate,
    compute_candidate_metrics,
    select_best_outcome_report,
    select_best_secondary_report,
)
from models.schemas import (
    AdVariant,
    DeliveryRecord,
    MarketingRequest,
    OutcomeReport,
    ParsedRequestSpec,
    SecondaryReport,
)
from tools.database_tools import DatasetRepository


@dataclass
class PerformanceContext:
    deliveries: List[DeliveryRecord]
    deliveries_by_id: Dict[str, DeliveryRecord]
    outcomes_by_delivery: Dict[str, List[OutcomeReport]]
    secondaries_by_delivery: Dict[str, List[SecondaryReport]]
    candidates: List[EvaluatedCandidate]
    candidates_map: Dict[Tuple[str, str], EvaluatedCandidate]
    referenced_deliveries: Dict[str, Dict[str, object]] = field(default_factory=dict)


class PerformanceIntelligenceAgent:
    """Retrieves cutoff-filtered delivery, outcome, and secondary records and evaluates candidates."""

    def __init__(self, repo: DatasetRepository) -> None:
        self.repo = repo

    def run(
        self,
        request: MarketingRequest,
        spec: ParsedRequestSpec,
        scope_ctx: ScopeContext,
        ads_by_id: Dict[str, AdVariant],
        ledger: EvidenceLedger,
    ) -> PerformanceContext:
        all_scope_ids = [s.scope_id for s in scope_ctx.all_scopes]
        deliveries = self.repo.get_delivery_performance(all_scope_ids, as_of=request.as_of)

        # Also fetch any explicitly referenced delivery_XXXX (e.g. peer or past benchmark extracts)
        extra_del_ids = [did for did in spec.referenced_delivery_ids if all(d.delivery_id != did for d in deliveries)]
        for did in extra_del_ids:
            d_obj = self.repo.get_delivery_by_id(did)
            if d_obj and d_obj.delivery_date <= request.as_of:
                deliveries.append(d_obj)

        deliveries_by_id = {d.delivery_id: d for d in deliveries}
        del_ids = list(deliveries_by_id.keys())

        all_outcomes = self.repo.get_outcome_reports(del_ids, as_of=request.as_of)
        all_secondaries = self.repo.get_secondary_metrics(del_ids, as_of=request.as_of)

        outcomes_by_del: Dict[str, List[OutcomeReport]] = {}
        for o in all_outcomes:
            outcomes_by_del.setdefault(o.delivery_id, []).append(o)
            ledger.register_known_id(o.report_id)

        secondaries_by_del: Dict[str, List[SecondaryReport]] = {}
        for s in all_secondaries:
            secondaries_by_del.setdefault(s.delivery_id, []).append(s)
            ledger.register_known_id(s.report_id)

        for d in deliveries:
            ledger.register_known_id(d.delivery_id)

        # Group client deliveries inside ELIGIBLE scopes by (ad_id, scope_id)
        eligible_scope_ids = {s.scope_id for s in scope_ctx.eligible_scopes}
        grouped: Dict[Tuple[str, str], List[DeliveryRecord]] = {}
        for d in deliveries:
            if d.scope_id not in eligible_scope_ids:
                continue
            ad = ads_by_id.get(d.ad_id)
            if ad is None or ad.ad_source != "campaign":
                continue
            grouped.setdefault((d.ad_id, d.scope_id), []).append(d)

        candidates: List[EvaluatedCandidate] = []
        candidates_map: Dict[Tuple[str, str], EvaluatedCandidate] = {}

        for (ad_id, scope_id), dels in grouped.items():
            scope = scope_ctx.scopes_by_id[scope_id]
            lim = scope_ctx.ad_limits_map.get((scope_id, ad_id))
            cand = compute_candidate_metrics(
                request=request,
                spec=spec,
                scope=scope,
                ad_id=ad_id,
                deliveries=dels,
                outcomes_by_delivery=outcomes_by_del,
                secondaries_by_delivery=secondaries_by_del,
                ad_limit=lim,
            )
            candidates.append(cand)
            candidates_map[(ad_id, scope_id)] = cand

            # Register outcome and secondary report citations for eligible scope evaluations
            loc = scope.region or scope.country
            for oid in cand.outcome_report_ids:
                ledger.add(
                    source_id=oid,
                    source_type="outcome_report",
                    detail=f"{loc} qualifying outcome report for {ad_id} ({cand.qualifying_outcomes if cand.qualifying_outcomes is not None else cand.outcome_status}).",
                    ad_id=ad_id,
                    scope_id=scope_id,
                )
            for sid in cand.secondary_report_ids:
                if cand.secondary_status == "confirmed" and cand.secondary_numerator is not None:
                    det = (
                        f"{request.secondary_metric} was {cand.secondary_numerator} of {cand.secondary_denominator} "
                        f"over {cand.secondary_window_days} days ({cand.secondary_value_pct:.2f}%)."
                    )
                elif cand.secondary_status == "pending":
                    exp = f" Expected {cand.secondary_settles_on}." if cand.secondary_settles_on else ""
                    det = f"{request.secondary_metric} is pending.{exp}"
                else:
                    det = f"{request.secondary_metric} is {cand.secondary_status}."
                ledger.add(
                    source_id=sid,
                    source_type="secondary_report",
                    detail=det,
                    ad_id=ad_id,
                    scope_id=scope_id,
                )

        # Inspect any explicitly referenced deliveries (e.g. peer or past benchmarks)
        ref_summaries: Dict[str, Dict[str, object]] = {}
        for did in spec.referenced_delivery_ids:
            d = deliveries_by_id.get(did)
            if not d:
                continue
            d_scope = self.repo.get_scope_by_id(d.scope_id)
            d_ad = ads_by_id.get(d.ad_id) or self.repo.get_ad(d.ad_id)
            d_outs = outcomes_by_del.get(did, [])
            d_secs = secondaries_by_del.get(did, [])
            best_o, _ = select_best_outcome_report(d_outs, request.success_event, request.as_of)
            best_s = select_best_secondary_report(d_secs, request.secondary_metric, request.as_of)

            # Determine why it is or isn't a usable benchmark
            reasons_unusable = []
            if d_ad and d_ad.ad_source == "peer":
                reasons_unusable.append(f"Peer ad ({d_ad.brand}) from a separate flight/offer")
            if d_scope and (d_scope.case_id is None or d_scope.eligible != 1):
                reasons_unusable.append("Ineligible or archived external scope")
            if best_o is None:
                reported_evs = [f"{o.event} ({o.stage}={o.count})" for o in d_outs]
                reasons_unusable.append(
                    f"Does not measure {request.success_event} (reports only: {', '.join(reported_evs) or 'none'})"
                )
            if best_s is None:
                reasons_unusable.append(f"Missing {request.secondary_metric} report")

            ref_summaries[did] = {
                "delivery": d,
                "ad": d_ad,
                "scope": d_scope,
                "best_outcome": best_o,
                "best_secondary": best_s,
                "all_outcomes": d_outs,
                "usable_benchmark": len(reasons_unusable) == 0,
                "benchmark_notes": "; ".join(reasons_unusable) if reasons_unusable else "Comparable goal, window, and metrics.",
            }
            ledger.add(
                source_id=did,
                source_type="reference_delivery",
                detail=f"Reference extract {did} ({d.ad_id}, ${d.spend_usd:g} spend): {ref_summaries[did]['benchmark_notes']}",
                ad_id=d.ad_id,
                scope_id=d.scope_id,
            )
            if d_ad:
                ledger.add(
                    source_id=d_ad.ad_id,
                    source_type="ad_variant",
                    detail=f"{d_ad.brand} ({d_ad.ad_source}) ad {d_ad.ad_id}: {(d_ad.ad_copy or '')[:100]}",
                    ad_id=d_ad.ad_id,
                )

        return PerformanceContext(
            deliveries=deliveries,
            deliveries_by_id=deliveries_by_id,
            outcomes_by_delivery=outcomes_by_del,
            secondaries_by_delivery=secondaries_by_del,
            candidates=candidates,
            candidates_map=candidates_map,
            referenced_deliveries=ref_summaries,
        )
