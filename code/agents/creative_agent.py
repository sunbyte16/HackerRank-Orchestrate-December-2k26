"""Agent 5: Creative Intelligence Agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from agents.performance_agent import PerformanceContext
from agents.scope_agent import ScopeContext
from intelligence.creative_intelligence import (
    evaluate_trafficking_eligibility,
    generate_creative_recommendations,
)
from intelligence.evidence_engine import EvidenceLedger
from models.provider import ModelProvider
from models.schemas import (
    AdVariant,
    CreativeRecommendation,
    MarketingRequest,
    ParsedRequestSpec,
    VideoSegmentMetric,
)
from tools.database_tools import DatasetRepository


@dataclass
class CreativeContext:
    ads_by_id: Dict[str, AdVariant]
    peer_ads: List[AdVariant]
    video_segments_by_del: Dict[str, List[VideoSegmentMetric]]
    trafficking_ineligible: Dict[Tuple[str, str], List[str]] = field(default_factory=dict)
    inspections: Dict[Tuple[str, str], Dict[str, object]] = field(default_factory=dict)


class CreativeIntelligenceAgent:
    """Inspects copy, images, videos, and trafficking eligibility across candidate ads."""

    def __init__(
        self,
        repo: DatasetRepository,
        dataset_dir: Path,
        cache_dir: Optional[Path] = None,
        provider: Optional[ModelProvider] = None,
    ) -> None:
        self.repo = repo
        self.dataset_dir = dataset_dir
        self.cache_dir = cache_dir
        self.provider = provider

    def load_catalog(self, campaign_id: str) -> Tuple[Dict[str, AdVariant], List[AdVariant]]:
        all_ads = self.repo.get_ad_catalog(campaign_id=campaign_id)
        ads_by_id = {a.ad_id: a for a in all_ads}
        peer_ads = [a for a in all_ads if a.ad_source == "peer"]
        return ads_by_id, peer_ads

    def inspect_candidates(
        self,
        request: MarketingRequest,
        spec: ParsedRequestSpec,
        scope_ctx: ScopeContext,
        perf_ctx: PerformanceContext,
        ads_by_id: Dict[str, AdVariant],
        peer_ads: List[AdVariant],
        ledger: EvidenceLedger,
    ) -> CreativeContext:
        del_ids = list(perf_ctx.deliveries_by_id.keys())
        seg_list = self.repo.get_video_segment_metrics(del_ids, as_of=request.as_of)
        segs_by_del: Dict[str, List[VideoSegmentMetric]] = {}
        for s in seg_list:
            segs_by_del.setdefault(s.delivery_id, []).append(s)
            ledger.register_known_id(s.segment_report_id)

        trafficking_ineligible: Dict[Tuple[str, str], List[str]] = {}
        inspections: Dict[Tuple[str, str], Dict[str, object]] = {}

        for cand in perf_ctx.candidates:
            ad = ads_by_id.get(cand.ad_id)
            if not ad:
                continue
            ledger.register_known_id(ad.ad_id)
            cand_segs: List[VideoSegmentMetric] = []
            for d in cand.deliveries:
                cand_segs.extend(segs_by_del.get(d.delivery_id, []))

            # Inspect whenever ad_limit has creative/trafficking text or request needs creative inspection
            has_limit_note = cand.ad_limit is not None and bool(cand.ad_limit.reason)
            if has_limit_note or spec.requires_creative_inspection or cand_segs:
                ok, fail_reasons, insp = evaluate_trafficking_eligibility(
                    ad=ad,
                    scope=cand.scope,
                    ad_limit=cand.ad_limit,
                    deliveries=cand.deliveries,
                    video_segments=cand_segs,
                    dataset_dir=self.dataset_dir,
                    cache_dir=self.cache_dir,
                    provider=self.provider,
                )
                inspections[(cand.ad_id, cand.scope.scope_id)] = insp
                if not ok:
                    trafficking_ineligible[(cand.ad_id, cand.scope.scope_id)] = fail_reasons
                    if cand.ad_limit:
                        ledger.add(
                            source_id=cand.ad_limit.limit_id,
                            source_type="ad_limit",
                            detail=cand.ad_limit.reason,
                            ad_id=cand.ad_id,
                            scope_id=cand.scope.scope_id,
                        )

        return CreativeContext(
            ads_by_id=ads_by_id,
            peer_ads=peer_ads,
            video_segments_by_del=segs_by_del,
            trafficking_ineligible=trafficking_ineligible,
            inspections=inspections,
        )

    def build_recommendations(
        self,
        request: MarketingRequest,
        spec: ParsedRequestSpec,
        creative_ctx: CreativeContext,
        perf_ctx: PerformanceContext,
        selected_ad_ids: List[str],
        ledger: EvidenceLedger,
    ) -> List[CreativeRecommendation]:
        # Include any peer ads referenced via delivery_XXXX even if catalog filter differed
        peer_pool = list(creative_ctx.peer_ads)
        for info in perf_ctx.referenced_deliveries.values():
            ad_obj = info.get("ad")
            if isinstance(ad_obj, AdVariant) and ad_obj.ad_source == "peer" and all(p.ad_id != ad_obj.ad_id for p in peer_pool):
                peer_pool.append(ad_obj)

        flat_insp = {f"{k[0]}@{k[1]}": v for k, v in creative_ctx.inspections.items()}
        recs = generate_creative_recommendations(
            request=request,
            spec=spec,
            ads_by_id=creative_ctx.ads_by_id,
            candidate_inspections=flat_insp,
            video_segments_by_del=creative_ctx.video_segments_by_del,
            deliveries_by_id=perf_ctx.deliveries_by_id,
            selected_ad_ids=selected_ad_ids,
            peer_ads=peer_pool,
            provider=self.provider,
        )
        for rec in recs:
            if rec.source_id and rec.source_id in ledger.known_source_ids:
                if rec.source_id.startswith("video-segment"):
                    ledger.add(
                        source_id=rec.source_id,
                        source_type="video_segment",
                        detail=rec.reason or rec.proposed_change,
                        ad_id=rec.ad_variant_id,
                    )
        return recs
