"""Pydantic schemas for internal agent state and the official output contract."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Input / Database Records
# ---------------------------------------------------------------------------

class MarketingRequest(BaseModel):
    case_id: str
    campaign_id: str
    question: str
    as_of: str
    decision_deadline: str
    budget_usd: float
    objective: str
    success_event: str
    outcome_value_usd: Optional[float] = None
    incentive_cost_usd: Optional[float] = None
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: float


class CampaignBrief(BaseModel):
    campaign_id: str
    title: str
    filename: str
    about: str
    primary_metric_desc: str
    qualifying_outcome_desc: str
    total_budget_usd: Optional[float] = None
    testing_allowance_usd: Optional[float] = None
    decision_deadline_note: str = ""
    raw_markdown: str


class CaseScope(BaseModel):
    scope_id: str
    case_id: Optional[str] = None
    country: str
    region: Optional[str] = None
    audience: str
    platform: str
    channel: str
    device: Optional[str] = None
    os: Optional[str] = None
    language: Optional[str] = None
    age_band: Optional[str] = None
    eligible: Optional[int] = None
    max_spend_usd: Optional[float] = None


class AdVariant(BaseModel):
    ad_id: str
    campaign_id: str
    ad_copy: Optional[str] = None
    cta: Optional[str] = None
    media_path: str = ""
    media_files: List[str] = Field(default_factory=list)
    ad_source: Literal["campaign", "peer"]
    brand: str


class DeliveryRecord(BaseModel):
    delivery_id: str
    scope_id: str
    delivery_date: str
    impressions: int
    clicks: int
    interactions: Optional[int] = None
    video_starts: Optional[int] = None
    spend_usd: float
    ad_id: str


class OutcomeReport(BaseModel):
    report_id: str
    delivery_id: str
    event: str
    stage: Literal["funnel", "outcome"]
    count: Optional[int] = None
    reported_on: str
    settles_on: Optional[str] = None
    measurement_definition: Optional[str] = None


class SecondaryReport(BaseModel):
    report_id: str
    delivery_id: str
    metric: str
    numerator: Optional[int] = None
    denominator: Optional[int] = None
    window_days: int
    reported_on: str
    settles_on: Optional[str] = None


class AdLimit(BaseModel):
    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: Optional[float] = None
    remaining_capacity: Optional[int] = None
    effective_on: str
    reported_on: str
    reason: str
    # Parsed structured attributes from reason
    is_indivisible_block: bool = False
    indivisible_block_price: Optional[float] = None
    signed_contribution_per_outcome: Optional[float] = None
    trafficking_requirements: List[str] = Field(default_factory=list)


class VideoSegmentMetric(BaseModel):
    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: Optional[int] = None
    reported_on: str


class ABTestRow(BaseModel):
    comparison_id: str
    arm_id: str
    delivery_id: str
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: str


# ---------------------------------------------------------------------------
# Structured Internal Agent Representations
# ---------------------------------------------------------------------------

class ParsedRequestSpec(BaseModel):
    case_id: str
    campaign_id: str
    as_of: str
    decision_deadline: str
    budget_usd: float
    objective: str
    success_event: str
    outcome_value_usd: Optional[float] = None
    incentive_cost_usd: Optional[float] = None
    per_ad_contributions: Dict[str, float] = Field(default_factory=dict)
    is_full_budget_reservation_mode: bool = False
    min_confirmed_outcomes: Optional[int] = None
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: float
    requires_creative_inspection: bool = False
    requires_ab_comparison: bool = False
    propose_future_test: bool = False
    test_cost_per_arm_usd: Optional[float] = None
    test_setup_fee_usd: Optional[float] = None
    test_result_deadline: Optional[str] = None
    referenced_delivery_ids: List[str] = Field(default_factory=list)
    referenced_ad_ids: List[str] = Field(default_factory=list)
    special_instructions: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Official output.csv Contract Models
# ---------------------------------------------------------------------------

class ScopeRef(BaseModel):
    scope_id: str


class AllocationItem(BaseModel):
    ad_variant_id: str
    scope: ScopeRef
    allocation_usd: float


MetricStatus = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]


class PrimaryMetricDetail(BaseModel):
    name: str
    value: Optional[float] = None
    unit: str
    status: MetricStatus


class SecondaryMetricDetail(BaseModel):
    name: str
    value: Optional[float] = None
    unit: str
    status: MetricStatus
    operator: str
    limit: float
    meets_limit: Optional[bool] = None
    numerator: Optional[int] = None
    denominator: Optional[int] = None


class DecisionMetricEntry(BaseModel):
    ad_variant_id: str
    scope: ScopeRef
    spend_usd: Optional[float] = None
    qualifying_outcomes: Optional[int] = None
    primary: PrimaryMetricDetail
    secondary: SecondaryMetricDetail


class CreativeRecommendation(BaseModel):
    ad_variant_id: Optional[str] = None
    element: str
    proposed_change: str
    reference: Optional[str] = None
    reason: Optional[str] = None
    source_id: Optional[str] = None


class ComparisonEntry(BaseModel):
    status: Literal["analyzed", "proposed"]
    comparison_id: Optional[str] = None
    arms: List[str] = Field(default_factory=list)
    varied: List[str] = Field(default_factory=list)
    held_fixed: List[str] = Field(default_factory=list)
    finding: Optional[str] = None
    decision_rule: Optional[str] = None
    estimated_cost_usd: Optional[float] = None
    available_for_test_usd: Optional[float] = None
    fits_budget: Optional[bool] = None
    fits_deadline: Optional[bool] = None
    timing_detail: Optional[str] = None


class EvidenceRef(BaseModel):
    source_id: str
    detail: str


class CampaignPlan(BaseModel):
    case_id: str
    allocations: List[AllocationItem] = Field(default_factory=list)
    unallocated_budget_usd: float = 0.0
    decision_metrics: List[DecisionMetricEntry] = Field(default_factory=list)
    creative_recommendations: List[CreativeRecommendation] = Field(default_factory=list)
    comparisons: List[ComparisonEntry] = Field(default_factory=list)
    evidence_refs: List[EvidenceRef] = Field(default_factory=list)
    rationale: str = ""
    # Internal trace metadata (not written to output.csv)
    trace: Dict[str, Any] = Field(default_factory=dict)
