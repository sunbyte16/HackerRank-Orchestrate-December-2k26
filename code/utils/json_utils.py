"""JSON serialization and CSV-safe formatting helpers."""

from __future__ import annotations

import json
import math
from typing import Any


def sanitize_numbers(obj: Any) -> Any:
    """Recursively convert NaN/Inf floats to None and preserve ints/floats cleanly."""
    if isinstance(obj, dict):
        return {k: sanitize_numbers(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_numbers(v) for v in obj]
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        # Clean integer-valued floats like 5.0 -> keep float or round nicely
        return round(obj, 4)
    return obj


def compact_json(obj: Any) -> str:
    """Serialize an object/array as compact, single-line UTF-8 JSON."""
    cleaned = sanitize_numbers(obj)
    return json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"))


def extract_json_object(text: str) -> Any:
    """Parse JSON from an LLM response, stripping optional markdown fences."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return json.loads(cleaned)
