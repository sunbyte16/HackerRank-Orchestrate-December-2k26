"""Agent 1: Request Understanding Agent."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Dict, Optional

from models.prompts import REQUEST_UNDERSTANDING_SYSTEM
from models.provider import ModelProvider
from models.schemas import MarketingRequest, ParsedRequestSpec


class RequestUnderstandingAgent:
    """Parses raw MarketingRequest fields and natural-language question into ParsedRequestSpec."""

    def __init__(self, provider: Optional[ModelProvider] = None) -> None:
        self.provider = provider

    def run(self, request: MarketingRequest) -> ParsedRequestSpec:
        q = request.question
        q_low = q.lower()

        # 1. Per-ad signed contributions in question text (e.g. "$22 per qualifying unit for ad_09 and $25 for ad_11")
        per_ad_contrib: Dict[str, float] = {}
        for m in re.finditer(r"\$([\d,.]+)\s*(?:per qualifying (?:unit|order)\s*)?for\s+(ad_\d+)", q, re.I):
            per_ad_contrib[m.group(2)] = float(m.group(1).replace(",", ""))
        # Also catch pattern "are $22 per qualifying unit for ad_09 and $25 for ad_11"
        m_pair = re.search(
            r"\$([\d,.]+)\s+per\s+qualifying\s+\w+\s+for\s+(ad_\d+)\s+and\s+\$([\d,.]+)\s+for\s+(ad_\d+)",
            q,
            re.I,
        )
        if m_pair:
            per_ad_contrib[m_pair.group(2)] = float(m_pair.group(1).replace(",", ""))
            per_ad_contrib[m_pair.group(4)] = float(m_pair.group(3).replace(",", ""))

        # 2. Full-budget reservation mode
        is_full_res = "reservations are full-budget alternatives" in q_low or "full-budget alternatives" in q_low

        # 3. Minimum confirmed outcomes
        min_conf: Optional[int] = None
        m_min = re.search(r"require at least (\d+) confirmed outcomes", q_low)
        if m_min:
            min_conf = int(m_min.group(1))

        # 4. Creative & A/B flags
        req_creative = any(
            k in q_low
            for k in (
                "creative edit",
                "creative detail",
                "new creative",
                "creative recommendation",
                "creative test",
                "copy",
                "image",
                "video",
                "timestamp",
                "opening",
                "shot",
                "crop",
                "headline",
                "cta",
                "language",
                "framing",
                "peer",
                "artwork",
                "footage",
                "brief",
                "wording on the live ads",
                "which message can travel",
            )
        )
        propose_test = bool(
            re.search(
                r"\b(propose|follow[- ]up|what to test next|recommend a .*test|design a .*test|sketch the .*test|draft a controlled test|suggest a controlled next test|useful next test|opening[- ]shot test|justify switching|controlled test|copy experiment|experiment at \$|verification[- ]message test|delivery[- ]message test|a/b design|choose the largest feasible slot)\b",
                q_low,
            )
        )
        req_ab = propose_test or any(
            k in q_low
            for k in (
                "comparison",
                "a/b",
                "completed arms",
                "both arms",
                "past readout",
                "finished test",
                "trial establish",
            )
        )

        # 5. Test cost / setup fee / result deadline
        test_per_arm: Optional[float] = None
        m_arm = re.search(
            r"(?:at least|reserve an experiment at|requires at least|minimum)\s*\$([\d,.]+)(?:-|\s)+(?:of media\s*)?(?:for each|per)[\s-]*arm",
            q_low,
        )
        if not m_arm:
            m_arm = re.search(r"\$([\d,.]+)\s*(?:-|\s)*per[\s-]*arm", q_low)
        if m_arm:
            test_per_arm = float(m_arm.group(1).replace(",", ""))

        setup_fee: Optional[float] = None
        m_fee = re.search(r"one-time\s*\$([\d,.]+)\s*(?:setup\s*)?fee", q_low)
        if m_fee:
            setup_fee = float(m_fee.group(1).replace(",", ""))

        test_deadline: Optional[str] = None
        months_pat = r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})"
        m_dl = re.search(
            rf"(?:result|readout|decision|need the test|report)\s+(?:date\s+)?(?:by|before)\s+{months_pat}",
            q,
            re.I,
        )
        if not m_dl:
            m_dl = re.search(rf"{months_pat}\s+result\s+deadline", q, re.I)
        if not m_dl:
            m_dl = re.search(rf"settled\s+result\s+by\s+{months_pat}", q, re.I)
        if m_dl:
            year = request.as_of[:4]
            try:
                dt = datetime.strptime(f"{year} {m_dl.group(1)} {m_dl.group(2)}", "%Y %B %d")
                test_deadline = dt.strftime("%Y-%m-%d")
            except ValueError:
                pass
        else:
            m_dl_iso = re.search(r"(?:result|use the result|report)\s+by\s+(202\d-\d{2}-\d{2})", q, re.I)
            if m_dl_iso:
                test_deadline = m_dl_iso.group(1)

        ref_dels = sorted(set(re.findall(r"delivery_\d+", q)))
        ref_ads = sorted(set(re.findall(r"ad_\d+", q)))

        special = []
        if "claims per $100" in q_low:
            special.append("report_claims_per_100_spend")
        if "additional return" in q_low or "second substitution" in q_low or "fewer project" in q_low:
            special.append("sensitivity_stress_test")
        if "percentage-point cushion" in q_low or "percentage-point gap" in q_low:
            special.append("report_secondary_margin")
        if "audited rate" in q_low or "qr sessions" in q_low:
            special.append("audited_qr_rate_check")

        return ParsedRequestSpec(
            case_id=request.case_id,
            campaign_id=request.campaign_id,
            as_of=request.as_of,
            decision_deadline=request.decision_deadline,
            budget_usd=request.budget_usd,
            objective=request.objective,
            success_event=request.success_event,
            outcome_value_usd=request.outcome_value_usd,
            incentive_cost_usd=request.incentive_cost_usd,
            per_ad_contributions=per_ad_contrib,
            is_full_budget_reservation_mode=is_full_res,
            min_confirmed_outcomes=min_conf,
            secondary_metric=request.secondary_metric,
            secondary_operator=request.secondary_operator,
            secondary_limit_pct=request.secondary_limit_pct,
            requires_creative_inspection=req_creative,
            requires_ab_comparison=req_ab,
            propose_future_test=propose_test,
            test_cost_per_arm_usd=test_per_arm,
            test_setup_fee_usd=setup_fee,
            test_result_deadline=test_deadline,
            referenced_delivery_ids=ref_dels,
            referenced_ad_ids=ref_ads,
            special_instructions=special,
        )
