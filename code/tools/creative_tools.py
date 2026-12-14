"""Multimodal creative inspection tools for copy, images, and videos."""

from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageStat

from models.prompts import CREATIVE_INSPECTION_SYSTEM
from models.provider import ModelProvider
from models.schemas import AdVariant, CaseScope, VideoSegmentMetric


def detect_copy_language(text: Optional[str]) -> str:
    """Detect script/language of ad copy deterministically."""
    if not text or not text.strip():
        return "none"
    if re.search(r"[\u0C00-\u0C7F]", text):
        return "te"
    if re.search(r"[\u0900-\u097F]", text):
        return "mr/hi"
    if re.search(r"[\u4E00-\u9FFF]", text):
        return "zh"
    if re.search(r"[àâçéèêëîïôûùüÿñæœ]", text.lower()):
        return "fr/es"
    return "en"


def inspect_ad_copy(ad: AdVariant, scope: Optional[CaseScope] = None) -> Dict[str, Any]:
    """Inspect ad headline, body copy, CTA, language, and audience language alignment."""
    copy = ad.ad_copy or ""
    lines = [ln.strip() for ln in copy.splitlines() if ln.strip()]
    lang = detect_copy_language(copy)
    scope_lang = (scope.language or "").split("-")[0].lower() if scope and scope.language else None
    audience_pref_lang = None
    if scope and scope.audience:
        m = re.search(r"Preferred language:\s*([A-Za-z]+)", scope.audience, re.I)
        if m:
            audience_pref_lang = m.group(1).lower()

    has_offer = bool(re.search(r"(free|%\s*off|₹\d+|\$\d+|discount|offer|grant|cashback|credit)", copy, re.I))
    has_question = "?" in copy
    return {
        "ad_id": ad.ad_id,
        "ad_source": ad.ad_source,
        "brand": ad.brand,
        "headline": lines[0] if lines else "",
        "lines": lines,
        "full_copy": copy,
        "cta": ad.cta,
        "language": lang,
        "scope_language": scope_lang,
        "audience_preferred_language": audience_pref_lang,
        "has_offer_or_incentive": has_offer,
        "has_question_hook": has_question,
    }


def _analyze_image_stats(path: Path) -> Dict[str, Any]:
    """Extract deterministic visual statistics from an image using Pillow and NumPy."""
    import numpy as np

    with Image.open(path) as img:
        rgb = img.convert("RGB")
        w, h = rgb.size
        stat = ImageStat.Stat(rgb)
        r_m, g_m, b_m = [round(x, 1) for x in stat.mean]
        brightness = round((r_m + g_m + b_m) / 3.0, 1)
        arr = np.asarray(rgb, dtype=np.float32)
        gray = arr.mean(axis=2)
        dark_fraction = round(float((gray < 60.0).mean()), 3)
        light_fraction = round(float((gray > 200.0).mean()), 3)
        # Check high-contrast bright text on medium background in upper half
        upper_gray = gray[: max(1, h // 2), :]
        upper_bright_fraction = round(float((upper_gray > 230.0).mean()), 3)

        dominant = "neutral"
        if r_m > g_m + 20 and r_m > b_m + 20:
            dominant = "red/warm"
        elif g_m > r_m + 15 and g_m > b_m + 15:
            dominant = "green"
        elif b_m > r_m + 15 and b_m > g_m + 15:
            dominant = "blue"
        elif brightness > 195:
            dominant = "light/white"
        elif brightness < 65:
            dominant = "dark/black"
        return {
            "file": path.name,
            "width": w,
            "height": h,
            "aspect_ratio": round(w / max(1, h), 3),
            "mean_rgb": [r_m, g_m, b_m],
            "brightness": brightness,
            "dark_fraction": dark_fraction,
            "light_fraction": light_fraction,
            "upper_bright_fraction": upper_bright_fraction,
            "dominant_tone": dominant,
        }


def inspect_image_creative(
    ad: AdVariant,
    dataset_dir: Path,
    provider: Optional[ModelProvider] = None,
    requirement_prompt: Optional[str] = None,
) -> Dict[str, Any]:
    """Inspect image creative(s) using local PIL analysis and VLM when available."""
    img_paths: List[Path] = []
    local_stats: List[Dict[str, Any]] = []
    missing_files: List[str] = []

    for rel in ad.media_files:
        p = dataset_dir / rel
        if p.exists() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            img_paths.append(p)
            try:
                local_stats.append(_analyze_image_stats(p))
            except Exception as exc:
                local_stats.append({"file": p.name, "error": str(exc)})
        elif p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            missing_files.append(rel)

    vlm_result: Optional[Dict[str, Any]] = None
    if provider and provider.is_llm_available and img_paths:
        req_text = requirement_prompt or "Describe the main product, people, background, embedded text, and CTA relevance."
        prompt = (
            f"Ad ID: {ad.ad_id} | Brand: {ad.brand} | CTA: {ad.cta or 'None'}\n"
            f"Ad Copy: {ad.ad_copy or 'None'}\n"
            f"Image count: {len(img_paths)} ({', '.join(p.name for p in img_paths)})\n"
            f"Inspection task / requirement: {req_text}"
        )
        # Limit carousel upload to first 4 images to manage token cost while seeing key frames
        resp = provider.generate(
            role="vision_inspector",
            system_prompt=CREATIVE_INSPECTION_SYSTEM,
            user_prompt=prompt,
            image_paths=img_paths[:4],
            expect_json=True,
        )
        if resp and isinstance(resp.parsed_json, dict):
            vlm_result = resp.parsed_json

    return {
        "ad_id": ad.ad_id,
        "media_type": "carousel" if len(ad.media_files) > 1 else ("image" if img_paths else "none"),
        "image_count": len(img_paths),
        "files": [str(p) for p in img_paths],
        "missing_files": missing_files,
        "local_stats": local_stats,
        "vlm_analysis": vlm_result,
    }


def _parse_mp4_duration_seconds(path: Path) -> Optional[float]:
    """Read MP4 mvhd box in pure Python to determine actual video duration in seconds."""
    try:
        data = path.read_bytes()
        idx = data.find(b"mvhd")
        if idx == -1 or idx + 24 > len(data):
            return None
        version = data[idx + 4]
        if version == 0:
            timescale, duration = struct.unpack(">II", data[idx + 16 : idx + 24])
        elif version == 1 and idx + 36 <= len(data):
            timescale, duration = struct.unpack(">IQ", data[idx + 24 : idx + 36])
        else:
            return None
        return round(duration / timescale, 2) if timescale > 0 else None
    except Exception:
        return None


def _extract_video_frames(
    video_path: Path,
    out_dir: Path,
    timestamps_sec: List[float],
) -> List[Path]:
    """Extract keyframes using OpenCV if installed; returns empty list otherwise."""
    try:
        import cv2  # type: ignore
    except ImportError:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []
    saved: List[Path] = []
    try:
        for t in timestamps_sec:
            out_file = out_dir / f"{video_path.stem}_{int(t * 1000)}ms.jpg"
            if out_file.exists():
                saved.append(out_file)
                continue
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if ok and frame is not None:
                cv2.imwrite(str(out_file), frame)
                saved.append(out_file)
    finally:
        cap.release()
    return saved


def format_ms_range(start_ms: int, end_ms: int) -> str:
    """Format millisecond range as MM:SS–MM:SS (with subsecond precision when needed)."""
    def _fmt(ms: int) -> str:
        sec = ms / 1000.0
        mins = int(sec // 60)
        rem = sec - mins * 60
        if abs(rem - round(rem)) < 0.05:
            return f"{mins:02d}:{int(round(rem)):02d}"
        return f"{mins:02d}:{rem:04.1f}"
    return f"{_fmt(start_ms)}–{_fmt(end_ms)}"


def inspect_video_creative(
    ad: AdVariant,
    dataset_dir: Path,
    segment_metrics: List[VideoSegmentMetric],
    cache_dir: Optional[Path] = None,
    provider: Optional[ModelProvider] = None,
    requirement_prompt: Optional[str] = None,
) -> Dict[str, Any]:
    """Inspect video creative metadata, segment engagement metrics, and keyframes via VLM if available."""
    video_paths = [
        dataset_dir / rel
        for rel in ad.media_files
        if (dataset_dir / rel).exists() and (dataset_dir / rel).suffix.lower() in (".mp4", ".mov", ".webm")
    ]
    duration_sec = _parse_mp4_duration_seconds(video_paths[0]) if video_paths else None

    segments_summary: List[Dict[str, Any]] = []
    seg_sample_times: List[float] = []

    for seg in segment_metrics:
        cta_rate = (
            round((seg.cta_clicks / seg.playbacks_at_start) * 100.0, 2)
            if (seg.cta_clicks is not None and seg.playbacks_at_start > 0)
            else None
        )
        completion_rate = (
            round((seg.playbacks_at_end / seg.playbacks_at_start) * 100.0, 2)
            if seg.playbacks_at_start > 0
            else None
        )
        segments_summary.append(
            {
                "segment_report_id": seg.segment_report_id,
                "delivery_id": seg.delivery_id,
                "start_ms": seg.segment_start_ms,
                "end_ms": seg.segment_end_ms,
                "timestamp": format_ms_range(seg.segment_start_ms, seg.segment_end_ms),
                "playbacks_at_start": seg.playbacks_at_start,
                "playbacks_at_end": seg.playbacks_at_end,
                "cta_clicks": seg.cta_clicks,
                "cta_clicks_per_100_starts": cta_rate,
                "retention_pct": completion_rate,
            }
        )
        mid_s = round((seg.segment_start_ms + seg.segment_end_ms) / 2000.0, 2)
        seg_sample_times.extend([round(seg.segment_start_ms / 1000.0 + 0.2, 2), mid_s])

    if seg_sample_times:
        # Sample strictly inside the playback segment window(s) that actually ran
        sample_times = sorted(set(seg_sample_times))[:5]
    else:
        sample_times = [0.5, 2.0, 4.0]
        if duration_sec and duration_sec > 6.0:
            sample_times.append(round(duration_sec * 0.5, 1))
            sample_times.append(max(0.5, round(duration_sec - 1.5, 1)))

    frames: List[Path] = []
    frame_rgb_stats: List[Dict[str, Any]] = []
    if video_paths and cache_dir is not None:
        frames = _extract_video_frames(
            video_paths[0],
            cache_dir / "frames",
            sorted(set(sample_times))[:6],
        )
        for fp in frames[:3]:
            try:
                frame_rgb_stats.append(_analyze_image_stats(fp))
            except Exception:
                pass

    vlm_result: Optional[Dict[str, Any]] = None
    if provider and provider.is_llm_available and frames:
        req_text = requirement_prompt or "Inspect the opening, product demo, CTA placement, and scene progression."
        seg_txt = "\n".join(
            f"- {s['timestamp']} ({s['segment_report_id']}): {s['playbacks_at_start']} starts, "
            f"{s['cta_clicks']} CTA clicks ({s['cta_clicks_per_100_starts']}%)"
            for s in segments_summary
        )
        prompt = (
            f"Ad ID: {ad.ad_id} | Brand: {ad.brand} | Duration: {duration_sec}s | CTA: {ad.cta or 'None'}\n"
            f"Ad Copy: {ad.ad_copy or 'None'}\n"
            f"Video segments:\n{seg_txt or 'None'}\n"
            f"Inspection task / requirement: {req_text}"
        )
        resp = provider.generate(
            role="video_inspector",
            system_prompt=CREATIVE_INSPECTION_SYSTEM,
            user_prompt=prompt,
            image_paths=frames[:5],
            expect_json=True,
        )
        if resp and isinstance(resp.parsed_json, dict):
            vlm_result = resp.parsed_json

    return {
        "ad_id": ad.ad_id,
        "media_type": "video" if video_paths else "none",
        "files": [str(p) for p in video_paths],
        "duration_seconds": duration_sec,
        "segments": segments_summary,
        "extracted_frames": [str(f) for f in frames],
        "frame_rgb_stats": frame_rgb_stats,
        "vlm_analysis": vlm_result,
    }
