"""Deterministic CSV schema, encoding, line-ending, and JSON structure validator."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, List, Set

from tools.csv_tools import REQUIRED_OUTPUT_COLUMNS


def validate_output_csv(csv_path: Path, expected_case_ids: List[str]) -> Dict[str, Any]:
    """Validate an output CSV file against the strict HackerRank Orchestrate contract."""
    errors: List[str] = []
    per_case_errors: Dict[str, List[str]] = {cid: [] for cid in expected_case_ids}

    if not csv_path.exists():
        return {"valid": False, "errors": [f"Output file does not exist: {csv_path}"], "per_case_errors": per_case_errors}

    raw_bytes = csv_path.read_bytes()
    if b"\r\n" in raw_bytes:
        errors.append("File contains CRLF line endings; LF required.")

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        return {"valid": False, "errors": [f"Invalid UTF-8 encoding: {exc}"], "per_case_errors": per_case_errors}

    lines = text.splitlines()
    if not lines:
        return {"valid": False, "errors": ["CSV file is empty."], "per_case_errors": per_case_errors}

    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        rows = list(reader)

    header = rows[0] if rows else []
    if header != REQUIRED_OUTPUT_COLUMNS:
        errors.append(f"Header mismatch. Expected {REQUIRED_OUTPUT_COLUMNS}, got {header}")

    data_rows = rows[1:]
    if len(data_rows) != len(expected_case_ids):
        errors.append(f"Row count mismatch. Expected {len(expected_case_ids)} data rows, got {len(data_rows)}")

    seen_ids: Set[str] = set()
    expected_set = set(expected_case_ids)
    json_cols = [1, 3, 4, 5, 6]

    for row_idx, row in enumerate(data_rows, start=2):
        if len(row) != len(REQUIRED_OUTPUT_COLUMNS):
            errors.append(f"Line {row_idx}: expected {len(REQUIRED_OUTPUT_COLUMNS)} columns, got {len(row)}")
            continue
        cid = row[0]
        if cid in seen_ids:
            errors.append(f"Duplicate case_id: {cid}")
        seen_ids.add(cid)
        if cid not in expected_set:
            errors.append(f"Unexpected case_id: {cid}")
            continue

        # Validate unallocated_budget_usd is numeric
        try:
            float(row[2])
        except ValueError:
            per_case_errors[cid].append(f"unallocated_budget_usd is not numeric: {row[2]!r}")

        # Validate each _json column
        for col_i in json_cols:
            col_name = REQUIRED_OUTPUT_COLUMNS[col_i]
            cell = row[col_i]
            if "\n" in cell or "\r" in cell:
                per_case_errors[cid].append(f"{col_name} is not single-line compact JSON.")
            try:
                parsed = json.loads(cell)
                if not isinstance(parsed, list):
                    per_case_errors[cid].append(f"{col_name} must be a JSON array, got {type(parsed).__name__}")
            except json.JSONDecodeError as exc:
                per_case_errors[cid].append(f"{col_name} invalid JSON: {exc}")

        if not row[7].strip():
            per_case_errors[cid].append("rationale is empty.")

    missing = expected_set - seen_ids
    if missing:
        errors.append(f"Missing {len(missing)} case_ids (sample: {sorted(missing)[:5]})")

    all_case_ok = all(len(v) == 0 for v in per_case_errors.values())
    return {
        "valid": len(errors) == 0 and all_case_ok,
        "row_count": len(data_rows),
        "errors": errors,
        "per_case_errors": per_case_errors,
    }
