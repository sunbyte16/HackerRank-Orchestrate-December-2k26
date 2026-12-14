"""Comparison and A/B test tool wrappers."""

from __future__ import annotations

from typing import Dict, List

from intelligence.ab_testing import (
    AnalyzedABTest,
    analyze_ab_tests,
    build_proposed_comparison,
)
from models.schemas import (
    ABTestRow,
    AdLimit,
    AdVariant,
    ComparisonEntry,
    DeliveryRecord,
    MarketingRequest,
    OutcomeReport,
    ParsedRequestSpec,
    SecondaryReport,
    VideoSegmentMetric,
)


def compare_ad_variants(
    request: MarketingRequest,
    ab_groups: Dict[str, List[ABTestRow]],
    deliveries_by_id: Dict[str, DeliveryRecord],
    outcomes_by_delivery: Dict[str, List[OutcomeReport]],
    secondaries_by_delivery: Dict[str, List[SecondaryReport]],
    ads_by_id: Dict[str, AdVariant],
    vid_segs_by_del: Dict[str, List[VideoSegmentMetric]],
) -> List[AnalyzedABTest]:
    return analyze_ab_tests(
        request=request,
        ab_groups=ab_groups,
        deliveries_by_id=deliveries_by_id,
        outcomes_by_delivery=outcomes_by_delivery,
        secondaries_by_delivery=secondaries_by_delivery,
        ads_by_id=ads_by_id,
        vid_segs_by_del=vid_segs_by_del,
    )


def generate_ab_test_proposal(
    request: MarketingRequest,
    spec: ParsedRequestSpec,
    arms: List[str],
    varied: List[str],
    held_fixed: List[str],
    decision_rule: str,
    unallocated_budget_usd: float,
    ad_limits: List[AdLimit],
) -> ComparisonEntry:
    return build_proposed_comparison(
        request=request,
        spec=spec,
        arms=arms,
        varied=varied,
        held_fixed=held_fixed,
        decision_rule=decision_rule,
        unallocated_budget_usd=unallocated_budget_usd,
        ad_limits=ad_limits,
    )
