"""Agent 2: Campaign Intelligence Agent."""

from __future__ import annotations

from typing import Optional

from intelligence.evidence_engine import EvidenceLedger
from models.schemas import CampaignBrief, MarketingRequest
from tools.database_tools import DatasetRepository


class CampaignIntelligenceAgent:
    """Retrieves and interprets the shared client campaign brief."""

    def __init__(self, repo: DatasetRepository) -> None:
        self.repo = repo

    def run(self, request: MarketingRequest, ledger: EvidenceLedger) -> Optional[CampaignBrief]:
        brief = self.repo.get_campaign_brief(request.campaign_id)
        if brief is not None:
            ledger.register_known_id(brief.campaign_id)
        ledger.add(
            source_id=request.case_id,
            source_type="request",
            detail=(
                f"{request.objective} for {request.success_event}. "
                f"Budget ${request.budget_usd:g}, cutoff {request.as_of}, "
                f"secondary {request.secondary_metric} {request.secondary_operator} {request.secondary_limit_pct:g}%."
            ),
        )
        return brief
