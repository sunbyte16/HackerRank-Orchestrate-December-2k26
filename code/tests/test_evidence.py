"""Tests for evidence ledger cutoff checks and citation verification."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from intelligence.evidence_engine import EvidenceLedger
from models.schemas import CampaignPlan, EvidenceRef
from tools.validation_tools import validate_evidence


def test_evidence_ledger_blocks_post_cutoff():
    ledger = EvidenceLedger(case_id="case_01", as_of="2026-06-05")
    with pytest.raises(ValueError, match="post-cutoff"):
        ledger.add("outcome-report_999", "outcome_report", "future", reported_on="2026-06-06")


def test_validate_evidence_rejects_unknown_id():
    plan = CampaignPlan(
        case_id="case_01",
        evidence_refs=[EvidenceRef(source_id="fabricated_999", detail="bogus")],
    )
    errs = validate_evidence(plan, {"case_01"})
    assert len(errs) == 1
