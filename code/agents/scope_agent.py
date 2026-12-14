"""Agent 4: Scope and Eligibility Agent."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

from intelligence.evidence_engine import EvidenceLedger
from models.schemas import AdLimit, CaseScope, MarketingRequest
from tools.database_tools import DatasetRepository


@dataclass
class ScopeContext:
    all_scopes: List[CaseScope]
    eligible_scopes: List[CaseScope]
    ineligible_scopes: List[CaseScope]
    scopes_by_id: Dict[str, CaseScope]
    ad_limits: List[AdLimit]
    ad_limits_map: Dict[Tuple[str, str], AdLimit]
    all_valid_ad_limits: List[AdLimit]


class ScopeEligibilityAgent:
    """Retrieves case scopes and cutoff-valid ad_limits, enforcing market/placement eligibility."""

    def __init__(self, repo: DatasetRepository) -> None:
        self.repo = repo

    def run(self, request: MarketingRequest, ledger: EvidenceLedger) -> ScopeContext:
        all_scopes = self.repo.get_case_scopes(request.case_id)
        eligible = [s for s in all_scopes if s.eligible == 1]
        ineligible = [s for s in all_scopes if s.eligible != 1]
        scopes_by_id = {s.scope_id: s for s in all_scopes}

        for s in all_scopes:
            loc = f"{s.region}, {s.country}" if s.region else s.country
            if s.eligible == 1:
                cap_str = f"Spend cap ${s.max_spend_usd:g}." if s.max_spend_usd is not None else "No scope cap."
                ledger.add(
                    source_id=s.scope_id,
                    source_type="case_scope",
                    detail=f"Eligible placement in {loc} ({s.platform} {s.channel}). {cap_str}",
                    scope_id=s.scope_id,
                )
            else:
                ledger.register_known_id(s.scope_id)

        scope_ids = [s.scope_id for s in all_scopes]
        # Retrieve latest effective ad_limits at or before as_of
        latest_limits = self.repo.get_ad_limits(scope_ids, as_of=request.as_of, latest_only=True)
        all_valid_limits = self.repo.get_ad_limits(scope_ids, as_of=request.as_of, latest_only=False)
        limits_map: Dict[Tuple[str, str], AdLimit] = {(l.scope_id, l.ad_id): l for l in latest_limits}
        for lim in all_valid_limits:
            ledger.register_known_id(lim.limit_id)

        return ScopeContext(
            all_scopes=all_scopes,
            eligible_scopes=eligible,
            ineligible_scopes=ineligible,
            scopes_by_id=scopes_by_id,
            ad_limits=latest_limits,
            ad_limits_map=limits_map,
            all_valid_ad_limits=all_valid_limits,
        )
