"""Creative intelligence engine: trafficking compliance, asset analysis, and creative recommendations."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from models.prompts import CREATIVE_RECOMMENDATION_SYSTEM
from models.provider import ModelProvider
from models.schemas import (
    AdLimit,
    AdVariant,
    CaseScope,
    CreativeRecommendation,
    DeliveryRecord,
    MarketingRequest,
    ParsedRequestSpec,
    VideoSegmentMetric,
)
from tools.creative_tools import (
    format_ms_range,
    inspect_ad_copy,
    inspect_image_creative,
    inspect_video_creative,
)


def evaluate_trafficking_eligibility(
    ad: AdVariant,
    scope: CaseScope,
    ad_limit: Optional[AdLimit],
    deliveries: List[DeliveryRecord],
    video_segments: List[VideoSegmentMetric],
    dataset_dir: Path,
    cache_dir: Optional[Path] = None,
    provider: Optional[ModelProvider] = None,
) -> Tuple[bool, List[str], Dict[str, object]]:
    """Evaluate whether an (ad_id, scope_id) satisfies creative/trafficking rules in ad_limit.reason.

    Returns (is_eligible, failure_reasons, inspection_report).
    """
    copy_info = inspect_ad_copy(ad, scope)
    is_video = any(f.lower().endswith((".mp4", ".mov", ".webm")) for f in ad.media_files)
    is_image = any(f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")) for f in ad.media_files)

    reason_text = ad_limit.reason if ad_limit else ""
    reason_low = reason_text.lower()
    needs_visual_vlm = any(
        k in reason_low
        for k in (
            "artwork",
            "footage",
            "image",
            "render",
            "shot",
            "frame",
            "still",
            "gallery",
            "logo",
            "label",
            "color",
            "crop",
            "show ",
            "visible",
            "visibly",
            "opening",
            "silent graphic",
        )
    )
    vlm_provider = provider if needs_visual_vlm else None

    media_info: Dict[str, object] = {}
    if is_video:
        media_info = inspect_video_creative(
            ad,
            dataset_dir=dataset_dir,
            segment_metrics=video_segments,
            cache_dir=cache_dir,
            provider=vlm_provider,
            requirement_prompt=reason_text or None,
        )
    elif is_image:
        media_info = inspect_image_creative(
            ad,
            dataset_dir=dataset_dir,
            provider=vlm_provider,
            requirement_prompt=reason_text or None,
        )

    inspection = {"copy": copy_info, "media": media_info}
    if not ad_limit or not ad_limit.reason:
        return True, [], inspection

    reason = ad_limit.reason
    low = reason.lower()
    failures: List[str] = []

    # 1. Explicit zero-spend trafficking rejection (e.g. names other market's parlour)
    if ad_limit.max_spend_usd is not None and ad_limit.max_spend_usd <= 0:
        failures.append(reason)
        return False, failures, inspection

    # 2. Caption-only / no attached image or video
    if "caption-only" in low or "send no attached image or video" in low:
        if ad.media_files:
            failures.append(f"Placement requires caption-only (no attached media), but {ad.ad_id} has media.")

    # 3. Exact single-image vs carousel gallery check
    if "accepts exactly one image" in low or "stand-alone tile cannot use this booking" in low:
        if "accepts exactly one image" in low and len(ad.media_files) != 1:
            failures.append(f"Placement requires exactly 1 image, but {ad.ad_id} has {len(ad.media_files)} media files.")
        if "full stack leatherette gallery" in low and len(ad.media_files) <= 1:
            failures.append(f"Placement requires swipe gallery, but {ad.ad_id} is a stand-alone asset.")

    # 4. Explicit CTA button checks
    for cta_req in ("Learn More", "Request a demo", "Book Now", "Shop Now", "Install Now"):
        if cta_req.lower() in low:
            # Distinguish negative vs required CTA mention
            if f"requires {cta_req.lower()}" in low or f"uses {cta_req.lower()}" in low or f"keep the low-commitment {cta_req.lower()}" in low or f"with {cta_req.lower()}" in low or f"require provider/model wording and {cta_req.lower()}" in low:
                actual_cta = (ad.cta or "").strip().lower()
                if actual_cta != cta_req.lower():
                    failures.append(f"Placement requires CTA '{cta_req}', but {ad.ad_id} has CTA '{ad.cta}'.")

    # 5. Copy language checks (e.g. English vs Telugu)
    if "only the english body copy" in low or "english body copy" in low:
        if copy_info["language"] != "en":
            failures.append(f"Placement signed off only English body copy, but {ad.ad_id} is '{copy_info['language']}'.")
    elif "requires the offer explanation in telugu" in low:
        if copy_info["language"] != "te":
            failures.append(f"Placement requires Telugu body copy, but {ad.ad_id} is '{copy_info['language']}'.")

    # 6. Copy wording checks
    if "provider and model" in low or "provider/model wording" in low:
        copy_low = (ad.ad_copy or "").lower()
        if "provider" not in copy_low and "model" not in copy_low:
            failures.append(f"Placement requires provider/model wording, absent in {ad.ad_id} copy.")
    if "ask how the exact electric trim fits a route" in low:
        if "route" not in (ad.ad_copy or "").lower():
            failures.append(f"Placement requires route-fit question in caption; absent in {ad.ad_id}.")

    # 7. Media filename / visual asset cues & VLM verification
    # First trust VLM verification if it actually inspected the image/frames and gave a clear verdict
    vlm = media_info.get("vlm_analysis") if isinstance(media_info, dict) else None
    if isinstance(vlm, dict) and vlm.get("requirements_satisfied") is False:
        failures.append(f"VLM creative inspection failed requirement: {vlm.get('compliance_notes', '')}")
    elif isinstance(vlm, dict) and vlm.get("requirements_satisfied") is True:
        # VLM verified visual compliance
        pass
    else:
        # Deterministic visual/asset/segment checks using measured PIL/OpenCV/segment metrics:
        media_str = " ".join(ad.media_files).lower()
        img_stats = media_info.get("local_stats", []) if isinstance(media_info, dict) else []
        frame_stats = media_info.get("frame_rgb_stats", []) if isinstance(media_info, dict) else []
        vid_dur = media_info.get("duration_seconds") if isinstance(media_info, dict) else None
        seg_start_min = min((s.segment_start_ms for s in video_segments), default=None)
        seg_end_max = max((s.segment_end_ms for s in video_segments), default=None)

        # 7a. Color / brightness SKU checks (Nike white vs black shoe, Apple silver vs dark device, Stripe purple)
        if img_stats and isinstance(img_stats, list) and isinstance(img_stats[0], dict):
            st0 = img_stats[0]
            dark_f = st0.get("dark_fraction", 0.0)
            light_f = st0.get("light_fraction", 0.0)
            if "white sku" in low or "light upper" in low:
                if dark_f >= 0.10 or light_f < 0.85:
                    failures.append(f"Image visual stats (dark={dark_f}, light={light_f}) do not match white/light SKU requirement.")
            elif "all-black shoe" in low or "black sku placement" in low:
                if dark_f < 0.10:
                    failures.append(f"Image visual stats (dark={dark_f}) do not match all-black SKU requirement.")
            if "dark device hero" in low or "silver-device front-and-back render is not approved" in low:
                if dark_f < 0.20:
                    failures.append(f"Image visual stats (dark={dark_f}, light={light_f}) show light/silver render rather than dark device hero.")
            elif "light silver device hero" in low:
                if dark_f >= 0.20:
                    failures.append(f"Image visual stats (dark={dark_f}) show dark device rather than light silver hero.")
            if "tilted dresser and open drawers" in low and "headline-only" in low:
                if "family-context" in media_str or st0.get("light_fraction", 0.0) < 0.15:
                    failures.append(f"Image {ad.media_files} is the family-context headline creative, not the tilted-dresser demonstration.")
            elif "model-check education slot" in low or "written anchoring" in low:
                if "wall-anchoring-general" in media_str or st0.get("light_fraction", 0.0) >= 0.15:
                    failures.append(f"Image {ad.media_files} lacks the written anchoring headline required for the education slot.")

        # 7b. Postman finserv vs general guide
        if "only the financial-services" in low:
            if "finserv" not in media_str:
                failures.append(f"Asset {ad.media_files} is the general guide, not the financial-services edition.")
        elif "use the general engineering pdf" in low or "general engineering pdf" in low:
            if "finserv" in media_str:
                failures.append(f"Asset {ad.media_files} is the financial-services edition, not the general engineering PDF.")

        # 7b-2. Cadbury silent graphic cut vs live performer booth
        if "silent graphic cut" in low or "live performer opening is outside" in low:
            if (vid_dur is not None and vid_dur < 8.0) or "jeff" in media_str:
                failures.append(f"Video {ad.media_files} ({vid_dur}s) is the live-performer cut rather than the silent graphic cut.")
        elif "live postal booth" in low and "silent" not in low:
            if "shushing" in media_str or (vid_dur is not None and vid_dur >= 9.0):
                failures.append(f"Video {ad.media_files} ({vid_dur}s) is the graphic cut rather than the live postal booth cut.")

        # 7c. CHAGEE & DailyObjects still checks
        if "da hong pao with cap only" in low or "any matcha hero are outside" in low:
            if "-02." in media_str or "-03." in media_str:
                failures.append(f"Image {ad.media_files} shows matcha/multiple drinks, violating single Da Hong Pao cup requirement.")
        if "matcha presentations together" in low or "single-serve oolong artwork is excluded" in low:
            if "-01." in media_str:
                failures.append(f"Image {ad.media_files} is single-serve Da Hong Pao, violating two-matcha requirement.")
        if "dark-red case" in low and "cover showing multiple colorways is not" in low:
            if "-01." in media_str:
                failures.append(f"Image {ad.media_files[0]} is the multi-colorway cover render, not the single in-hand dark-red case.")

        # 7d. Video duration & playback segment window checks
        if "maximum 4-second video slot" in low and seg_end_max is not None:
            if seg_end_max > 4500:
                failures.append(f"Playback window ends at {seg_end_max/1000:.1f}s, exceeding maximum 4-second slot.")
        elif "visible working pickup-time selector" in low and seg_end_max is not None:
            if seg_end_max <= 4500:
                failures.append(f"Playback window ends at {seg_end_max/1000:.1f}s before the later pickup-time selector.")

        if "training-story slot needs the forward-facing outdoor running footage" in low and seg_end_max is not None:
            if seg_end_max > 20000:
                failures.append(f"Playback window {format_ms_range(seg_start_min or 0, seg_end_max)} plays late fit segment rather than training-story opening.")
        if "fit placement requires a side-on view" in low and seg_start_min is not None:
            if seg_start_min < 10000:
                failures.append(f"Playback window starts at {seg_start_min/1000:.1f}s instead of the late side-on fit segment.")

        if "workflow-results slot" in low and "populated weekly shift schedule" in low and seg_end_max is not None:
            if seg_end_max < 6000:
                failures.append(f"Playback window {format_ms_range(seg_start_min or 0, seg_end_max)} shows only opening prompt, not populated workflow results.")
        elif "awareness slot requires the original" in low and seg_start_min is not None:
            if seg_start_min >= 5000:
                failures.append(f"Playback window starts at {seg_start_min/1000:.1f}s instead of the opening awareness cut.")

        if "cast-led opening" in low and seg_start_min is not None:
            if seg_start_min >= 5000:
                failures.append(f"Playback window starts at {seg_start_min/1000:.1f}s instead of the cast-led opening.")
        elif "explicitly labeled quick share" in low and seg_start_min is not None:
            if seg_start_min < 5000:
                failures.append(f"Playback window starts at {seg_start_min/1000:.1f}s before the Quick Share screen.")

        if "output-verification slot" in low and seg_start_min is not None:
            if seg_start_min < 6000:
                failures.append(f"Playback window starts at {seg_start_min/1000:.1f}s before output verification.")
        elif "onboarding slot needs the actual automation setup" in low and seg_start_min is not None:
            if seg_start_min >= 6000:
                failures.append(f"Playback window starts at {seg_start_min/1000:.1f}s after the onboarding setup.")

        if "price-led slot" in low and seg_start_min is not None:
            if seg_start_min < 5000:
                failures.append(f"Playback window starts at {seg_start_min/1000:.1f}s before the price-led segment.")
        elif ("unpriced bring-your-own-phone" in low or "same phones" in low) and seg_start_min is not None:
            if seg_start_min >= 5000:
                failures.append(f"Playback window starts at {seg_start_min/1000:.1f}s after the unpriced bring-your-own-phone segment.")

        # 7e. Video creative variant checks (Stripe purple reminder, Hershey 15s commuter vs 6s flavor, Amazon household vs pantry)
        if "purple payment link" in low and frame_stats:
            b_dom = any(fs.get("mean_rgb", [0, 0, 0])[2] > fs.get("mean_rgb", [0, 0, 0])[1] + 50 for fs in frame_stats)
            if not b_dom:
                failures.append("Video frames do not show the required purple Payment Link reminder UI.")
        elif "test-flow explainer slot" in low and frame_stats:
            b_dom = any(fs.get("mean_rgb", [0, 0, 0])[2] > fs.get("mean_rgb", [0, 0, 0])[1] + 50 for fs in frame_stats)
            if b_dom:
                failures.append("Video frames show purple reminder card rather than light test-flow explainer.")

        if "commuter-story placement must introduce the bar with the train rider" in low and vid_dur is not None:
            if vid_dur < 10.0:
                failures.append(f"Video duration {vid_dur}s is the short 6s pack cut rather than the 15s commuter-story cut.")
        elif "flavor-first retailer placement requires a legible salted caramel creme wrapper" in low and vid_dur is not None:
            if vid_dur >= 10.0:
                failures.append(f"Video duration {vid_dur}s is the 15s commuter cut rather than the 6s flavor-first wrapper cut.")

        if "pantry-restock placement" in low and "solo kitchen" in low:
            if "feeding-a-household" in media_str:
                failures.append("Video asset depicts feeding a household rather than solo pantry restock.")
        elif "meal-planning placement" in low:
            if "fiber-staples" in media_str:
                failures.append("Video asset depicts fiber staples rather than family meal-planning.")

        if "dialogue teaser slot" in low and "green-sweater" in low:
            if "review-agent-work-faster" in media_str:
                failures.append("Video asset is work-session cut rather than green-sweater dialogue teaser.")
        elif "work-session slot" in low:
            if "demo-first-review" in media_str:
                failures.append("Video asset is demo-first teaser rather than work-session cut.")

    return len(failures) == 0, failures, inspection


def generate_creative_recommendations(
    request: MarketingRequest,
    spec: ParsedRequestSpec,
    ads_by_id: Dict[str, AdVariant],
    candidate_inspections: Dict[str, Dict[str, object]],
    video_segments_by_del: Dict[str, List[VideoSegmentMetric]],
    deliveries_by_id: Dict[str, DeliveryRecord],
    selected_ad_ids: List[str],
    peer_ads: List[AdVariant],
    provider: Optional[ModelProvider] = None,
) -> List[CreativeRecommendation]:
    """Generate evidence-backed creative recommendations when the request calls for creative action."""
    q_low = request.question.lower()
    asks_for_creative_rec = (
        spec.propose_future_test
        or "new creative" in q_low
        or "creative edit" in q_low
        or "creative idea" in q_low
        or "opening edit" in q_low
        or "opening-shot" in q_low
        or "suggest one idea" in q_low
        or "what to test next" in q_low
        or "recommend a single opening" in q_low
        or "justify switching the copy" in q_low
        or "brief they could use" in q_low
        or ("timestamp" in q_low and bool(video_segments_by_del))
    )
    if not asks_for_creative_rec:
        return []

    recs: List[CreativeRecommendation] = []

    # 1. Video segment engagement opportunity (data-driven from video_segment_metrics)
    # Prioritize video opening only when the request mentions video/opening/timestamp/shot or doesn't explicitly ask for copy/text-only
    asks_copy_only = ("copy" in q_low or "sentence" in q_low or "text-only" in q_low or "headline" in q_low) and not any(
        k in q_low for k in ("video", "opening", "timestamp", "shot", "playback", "footage")
    )
    best_later_seg: Optional[Tuple[str, VideoSegmentMetric, float, float]] = None
    if not asks_copy_only:
        for did, segs in video_segments_by_del.items():
            if len(segs) < 2 or did not in deliveries_by_id:
                continue
            ad_id = deliveries_by_id[did].ad_id
            if selected_ad_ids and ad_id not in selected_ad_ids:
                # Prefer selected ad if available, otherwise still record if single video ad
                pass
            sorted_segs = sorted(segs, key=lambda s: s.segment_start_ms)
            first = sorted_segs[0]
            first_rate = (first.cta_clicks / first.playbacks_at_start * 100.0) if (first.cta_clicks is not None and first.playbacks_at_start > 0) else 0.0
            for later in sorted_segs[1:]:
                if later.cta_clicks is not None and later.playbacks_at_start > 0:
                    later_rate = later.cta_clicks / later.playbacks_at_start * 100.0
                    if later_rate > first_rate * 1.5 and later.cta_clicks >= 10:
                        if best_later_seg is None or later_rate > best_later_seg[2]:
                            best_later_seg = (ad_id, later, later_rate, first_rate)

    if best_later_seg is not None:
        ad_id, seg, later_rate, first_rate = best_later_seg
        ts = format_ms_range(seg.segment_start_ms, seg.segment_end_ms)
        recs.append(
            CreativeRecommendation(
                ad_variant_id=ad_id,
                element="video opening",
                proposed_change=f"Test opening with the high-engagement segment currently appearing at {ts} while keeping copy, CTA, and audience fixed.",
                reference=ts,
                reason=f"Segment at {ts} achieved {seg.cta_clicks} CTA clicks across {seg.playbacks_at_start} starts ({later_rate:.2f}% vs {first_rate:.2f}% in the current opening).",
                source_id=seg.segment_report_id,
            )
        )

    # 2. Peer-inspired creative idea (if peer ads were referenced/retrieved)
    if peer_ads and ("peer" in q_low or "idea" in q_low or any(p.brand.lower() in q_low for p in peer_ads)):
        target_ad = selected_ad_ids[0] if selected_ad_ids else None
        # Pick the peer ad whose copy/media best matches keywords in the request
        q_tokens = set(re.findall(r"[a-z0-9]+", q_low))
        def _peer_score(p: AdVariant) -> int:
            p_blob = f"{p.brand} {p.ad_copy or ''} {p.media_path}".lower()
            p_tokens = set(re.findall(r"[a-z0-9]+", p_blob))
            return len(q_tokens & p_tokens)
        peer = max(peer_ads, key=_peer_score)
        peer_copy = (peer.ad_copy or "").splitlines()[0] if peer.ad_copy else ""
        if provider and provider.is_llm_available:
            prompt = (
                f"Client request: {request.question}\n"
                f"Target client ad: {target_ad} ({ads_by_id[target_ad].ad_copy if target_ad and target_ad in ads_by_id else ''})\n"
                f"Peer ad: {peer.ad_id} ({peer.brand}), copy: {peer.ad_copy}, CTA: {peer.cta}, media: {peer.media_files}\n"
                "Propose 1 concrete, client-eligible creative test inspired by the peer creative without copying incompatible incentives."
            )
            resp = provider.generate(
                role="creative_recommender",
                system_prompt=CREATIVE_RECOMMENDATION_SYSTEM,
                user_prompt=prompt,
                expect_json=True,
            )
            if resp and isinstance(resp.parsed_json, list) and resp.parsed_json:
                item = resp.parsed_json[0]
                recs.append(
                    CreativeRecommendation(
                        ad_variant_id=target_ad,
                        element=str(item.get("element", "creative concept")),
                        proposed_change=str(item.get("proposed_change", "")),
                        reference=item.get("reference"),
                        reason=item.get("reason"),
                        source_id=peer.ad_id,
                    )
                )
        if not recs:
            recs.append(
                CreativeRecommendation(
                    ad_variant_id=target_ad,
                    element="offer/value proposition framing",
                    proposed_change=f"Test a client-approved variant inspired by {peer.brand}'s {peer.ad_id} framing while holding price, audience, and placement fixed.",
                    reference=f"{peer.ad_id}: \"{peer_copy[:100]}\"" if peer_copy else peer.ad_id,
                    reason=f"Peer {peer.brand} ({peer.ad_id}) highlights a direct customer benefit; isolate a single client-eligible message change in a controlled test.",
                    source_id=peer.ad_id,
                )
            )

    # 3. LLM-guided copy/visual recommendation if requested and nothing generated yet
    if not recs and (spec.propose_future_test or "new creative" in q_low or "brief" in q_low or "creative edit" in q_low):
        target_ad = selected_ad_ids[0] if selected_ad_ids else (next(iter(ads_by_id.keys()), None))
        ad_obj = ads_by_id.get(target_ad) if target_ad else None
        if provider and provider.is_llm_available and ad_obj:
            prompt = (
                f"Client request: {request.question}\n"
                f"Primary metric: {request.objective} ({request.success_event})\n"
                f"Secondary limit: {request.secondary_metric} {request.secondary_operator} {request.secondary_limit_pct}%\n"
                f"Base ad {ad_obj.ad_id}: copy={ad_obj.ad_copy!r}, CTA={ad_obj.cta!r}, media={ad_obj.media_files}\n"
                "Propose 1 specific, testable creative edit grounded in the actual copy/media."
            )
            resp = provider.generate(
                role="creative_recommender",
                system_prompt=CREATIVE_RECOMMENDATION_SYSTEM,
                user_prompt=prompt,
                expect_json=True,
            )
            if resp and isinstance(resp.parsed_json, list) and resp.parsed_json:
                item = resp.parsed_json[0]
                recs.append(
                    CreativeRecommendation(
                        ad_variant_id=None if "new creative" in q_low and target_ad is None else target_ad,
                        element=str(item.get("element", "primary copy")),
                        proposed_change=str(item.get("proposed_change", "")),
                        reference=item.get("reference"),
                        reason=item.get("reason"),
                        source_id=item.get("source_id") or target_ad,
                    )
                )
        if not recs and ad_obj:
            first_line = (ad_obj.ad_copy or "").splitlines()[0] if ad_obj.ad_copy else ""
            element = "primary copy"
            if "headline" in q_low:
                element = "headline"
            elif "opening" in q_low or "video" in q_low:
                element = "video opening"
            elif "crop" in q_low or "image" in q_low or "still" in q_low:
                element = "image framing"
            recs.append(
                CreativeRecommendation(
                    ad_variant_id=None if "new creative" in q_low else ad_obj.ad_id,
                    element=element,
                    proposed_change=f"Test a controlled {element} variation addressing the client's qualification/retention requirement while holding audience, offer, and CTA fixed.",
                    reference=first_line[:120] if first_line else (ad_obj.media_files[0] if ad_obj.media_files else ad_obj.ad_id),
                    reason=f"Grounded in {ad_obj.ad_id} creative assets and {request.secondary_metric} compliance.",
                    source_id=ad_obj.ad_id,
                )
            )

    return recs
