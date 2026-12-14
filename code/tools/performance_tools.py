"""Performance calculation tool wrappers."""

from __future__ import annotations

from typing import Dict, List, Optional

from intelligence.metric_engine import EvaluatedCandidate, compute_candidate_metrics
from models.schemas import (
    AdLimit,
    CaseScope,
    DeliveryRecord,
    MarketingRequest,
    OutcomeReport,
    ParsedRequestSpec,
    SecondaryReport,
)


def calculate_primary_and_secondary_metrics(
    request: MarketingRequest,
    spec: ParsedRequestSpec,
    scope: CaseScope,
    ad_id: str,
    deliveries: List[DeliveryRecord],
    outcomes_by_delivery: Dict[str, List[OutcomeReport]],
    secondaries_by_delivery: Dict[str, List[SecondaryReport]],
    ad_limit: Optional[AdLimit] = None,
) -> EvaluatedCandidate:
    """Compute primary and secondary metrics for one (ad_id, scope) candidate."""
    return compute_candidate_metrics(
        request=request,
        spec=spec,
        scope=scope,
        ad_id=ad_id,
        deliveries=deliveries,
        outcomes_by_delivery=outcomes_by_delivery,
        secondaries_by_delivery=secondaries_by_delivery,
        ad_limit=ad_limit,
    )


def calculate_ctr_pct(clicks: int, impressions: int) -> Optional[float]:
    if impressions <= 0:
        return None
    return round((clicks / impressions) * 100.0, 2)


def calculate_funnel_conversion_pct(outcomes: Optional[int], funnel_count: Optional[int]) -> Optional[float]:
    if outcomes is None or funnel_count is None or funnel_count <= 0:
        return None
    return round((outcomes / funnel_count) * 100.0, 2)
