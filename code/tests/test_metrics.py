"""Tests for primary/secondary metric calculation, provisional filtering, and boundary operators."""

from __future__ import annotations

import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from intelligence.metric_engine import (
    evaluate_secondary_limit,
    is_provisional_outcome_report,
    select_best_outcome_report,
)
from models.schemas import OutcomeReport


def test_provisional_dashboard_excluded_when_signed_exists():
    reports = [
        OutcomeReport(
            report_id="r1",
            delivery_id="d1",
            event="confirmed_eligible_kit_request",
            stage="outcome",
            count=23,
            reported_on="2026-01-26",
            measurement_definition="Signed seven-day reconciliation.",
        ),
        OutcomeReport(
            report_id="r2",
            delivery_id="d1",
            event="confirmed_eligible_kit_request",
            stage="outcome",
            count=27,
            reported_on="2026-01-29",
            measurement_definition="Operational dashboard export. Rolling 14-day request submissions.",
        ),
    ]
    assert is_provisional_outcome_report(reports[1]) is True
    assert is_provisional_outcome_report(reports[0]) is False
    best, _ = select_best_outcome_report(reports, "confirmed_eligible_kit_request", "2026-01-29")
    assert best is not None
    assert best.report_id == "r1"
    assert best.count == 23


def test_secondary_limit_boundary_operators():
    assert evaluate_secondary_limit(94.0, ">=", 94.0) is True
    assert evaluate_secondary_limit(93.99, ">=", 94.0) is False
    assert evaluate_secondary_limit(10.0, "<=", 10.0) is True
    assert evaluate_secondary_limit(10.01, "<=", 10.0) is False
    assert evaluate_secondary_limit(None, "<=", 10.0) is None
