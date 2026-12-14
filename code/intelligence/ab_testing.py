"""A/B comparison analysis and future experiment proposal engine."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from intelligence.metric_engine import (
    evaluate_secondary_limit,
    is_provisional_outcome_report,
    select_best_outcome_report,
    select_best_secondary_report,
)
from models.schemas import (
    ABTestRow,
    AdLimit,
    AdVariant,
    CaseScope,
    ComparisonEntry,
    DeliveryRecord,
    MarketingRequest,
    OutcomeReport,
    ParsedRequestSpec,
    SecondaryReport,
    VideoSegmentMetric,
)


NON_POOLABLE_MARKERS = (
    "automatic audience expansion",
    "unlinked roster",
    "cannot be joined back",
    "never used the first-install assignment roster",
    "repeat shoppers from the assigned panel",
    "no cross-list receipt or shopper key",
    "cannot clear household overlap",
    "additional device assignment",
    "scope recorded separately from the main panel",
    "still open at the booking cutoff",
)

POOLABLE_MARKERS = (
    "disjoint subjects",
    "one eligible assignment per subject",
    "distinct eligible keys",
    "passed deduplication",
    "assigned treatment has multiple deliveries",
)


@dataclass
class ArmAnalysis:
    arm_id: str
    delivery_ids: List[str]
    ad_ids: List[str]
    scope_ids: List[str]
    spend_usd: float
    outcomes: Optional[int]
    outcome_status: str
    cpo: Optional[float]
    sec_num: Optional[int]
    sec_den: Optional[int]
    sec_rate_pct: Optional[float]
    sec_status: str
    meets_limit: Optional[bool]
    assignment_notes: List[str] = field(default_factory=list)
    changed_notes: List[str] = field(default_factory=list)
    fixed_notes: List[str] = field(default_factory=list)


@dataclass
class AnalyzedABTest:
    comparison_id: str
    arms: List[ArmAnalysis]
    is_poolable: bool
    confounding_notes: List[str]
    isolated_element: Optional[str]
    varied: List[str]
    held_fixed: List[str]
    finding: str
    evidence_ids: List[str] = field(default_factory=list)


def _detect_language(text: Optional[str]) -> str:
    if not text:
        return "unknown"
    if re.search(r"[\u0C00-\u0C7F]", text):
        return "te"  # Telugu
    if re.search(r"[\u0900-\u097F]", text):
        return "mr/hi"  # Devanagari (Marathi/Hindi)
    if re.search(r"[\u4E00-\u9FFF]", text):
        return "zh"
    if re.search(r"[àâçéèêëîïôûùüÿñæœ]", text.lower()):
        return "fr/es"
    return "en"


def _extract_varied_and_fixed(
    rows: List[ABTestRow],
    ads_by_id: Dict[str, AdVariant],
    dels_by_id: Dict[str, DeliveryRecord],
    vid_segs_by_del: Dict[str, List[VideoSegmentMetric]],
) -> Tuple[List[str], List[str], Optional[str], List[str]]:
    """Extract varied elements, held-fixed conditions, isolated variable, and confounders."""
    changed_texts = " ".join(r.changed_element for r in rows)
    fixed_texts = " ".join(r.held_fixed for r in rows)
    assign_texts = " ".join(r.assignment_method for r in rows)

    varied: List[str] = []
    confounders: List[str] = []

    low_c = changed_texts.lower()
    if "video to text only" in low_c or "text to video" in low_c:
        varied.append("video attached versus text only")
    if "both cup composition and featured flavor" in low_c or ("cup" in low_c and "flavor" in low_c):
        varied.extend(["flavor", "cup composition"])
        confounders.append("Multiple elements changed together (flavor and cup composition); cannot isolate a single element.")
    if "different languages" in low_c or "language" in low_c:
        langs = set()
        for r in rows:
            d = dels_by_id.get(r.delivery_id)
            if d and d.ad_id in ads_by_id:
                langs.add(_detect_language(ads_by_id[d.ad_id].ad_copy))
        varied.append(f"ad copy language ({'/'.join(sorted(langs))})" if langs else "ad copy language")
    if "playback window" in low_c or "presentation" in low_c:
        # Check if video segments differ across arms
        arm_windows = {}
        for r in rows:
            segs = vid_segs_by_del.get(r.delivery_id, [])
            if segs:
                s_ms = min(s.segment_start_ms for s in segs)
                e_ms = max(s.segment_end_ms for s in segs)
                arm_windows[r.arm_id] = f"{s_ms/1000:.1f}s-{e_ms/1000:.1f}s"
        if len(set(arm_windows.values())) > 1:
            varied.append("video playback window (" + " vs ".join(f"{k}: {v}" for k, v in sorted(arm_windows.items())) + ")")
        elif not varied:
            varied.append("creative presentation")

    if not varied:
        # Extract concise sentence from changed_element of arm_02 if present
        arm2_rows = [r for r in rows if r.arm_id != "arm_01"]
        src = arm2_rows[0].changed_element if arm2_rows else rows[0].changed_element
        # Look for quoted addition or concise phrase
        m_add = re.search(r"adds\s+“([^”]+)”", src)
        if m_add:
            varied.append(f"added line: “{m_add.group(1)}”")
        else:
            varied.append(src[:140].strip())

    # Held fixed extraction
    held_fixed: List[str] = []
    low_f = fixed_texts.lower()
    for kw, label in [
        ("audience", "audience"),
        ("placement", "placement"),
        ("copy", "copy"),
        ("caption", "caption"),
        ("cta", "CTA"),
        ("offer", "offer"),
        ("destination", "destination"),
        ("media", "media asset"),
        ("spend", "spend"),
        ("delivery dates", "delivery dates"),
        ("market", "market"),
    ]:
        if kw in low_f and label not in held_fixed:
            held_fixed.append(label)
    if not held_fixed:
        held_fixed = ["audience", "placement", "delivery dates"]

    # Check pooling / confounding markers in assignment_method
    low_a = assign_texts.lower()
    for marker in NON_POOLABLE_MARKERS:
        if marker in low_a:
            confounders.append(f"Confounder detected in assignment: {marker}.")

    isolated = varied[0] if len(varied) == 1 and not confounders else None
    return varied, held_fixed, isolated, confounders


def analyze_ab_tests(
    request: MarketingRequest,
    ab_groups: Dict[str, List[ABTestRow]],
    deliveries_by_id: Dict[str, DeliveryRecord],
    outcomes_by_delivery: Dict[str, List[OutcomeReport]],
    secondaries_by_delivery: Dict[str, List[SecondaryReport]],
    ads_by_id: Dict[str, AdVariant],
    vid_segs_by_del: Dict[str, List[VideoSegmentMetric]],
) -> List[AnalyzedABTest]:
    """Analyze every completed A/B comparison available by request.as_of."""
    results: List[AnalyzedABTest] = []
    for comp_id, rows in sorted(ab_groups.items()):
        # Ensure all rows reported_on <= as_of
        valid_rows = [r for r in rows if r.reported_on <= request.as_of]
        if not valid_rows:
            continue

        assign_blob = " ".join(r.assignment_method.lower() for r in valid_rows)
        is_poolable = not any(m in assign_blob for m in NON_POOLABLE_MARKERS)

        by_arm: Dict[str, List[ABTestRow]] = {}
        for r in valid_rows:
            by_arm.setdefault(r.arm_id, []).append(r)

        arm_analyses: List[ArmAnalysis] = []
        evidence_ids: List[str] = [comp_id]
        for arm_id, arm_rows in sorted(by_arm.items()):
            d_ids = [r.delivery_id for r in arm_rows]
            # If non-poolable and multiple deliveries in an arm, only evaluate the main delivery
            # (or keep separate note) to avoid invalid pooling!
            eval_d_ids = d_ids if is_poolable else [d_ids[0]]
            dels = [deliveries_by_id[did] for did in eval_d_ids if did in deliveries_by_id]
            spend = sum(d.spend_usd for d in dels)
            ad_ids = sorted(set(d.ad_id for d in dels))
            scope_ids = sorted(set(d.scope_id for d in dels))

            tot_out = 0
            out_pending = False
            out_missing = False
            for d in dels:
                evidence_ids.append(d.delivery_id)
                outs = [o for o in outcomes_by_delivery.get(d.delivery_id, []) if o.reported_on <= request.as_of]
                best_o, _ = select_best_outcome_report(outs, request.success_event, request.as_of)
                if best_o is None:
                    out_missing = True
                else:
                    evidence_ids.append(best_o.report_id)
                    if is_provisional_outcome_report(best_o) or best_o.count is None:
                        out_pending = True
                    else:
                        tot_out += best_o.count

            if out_pending:
                o_status = "pending"
                o_val: Optional[int] = None
            elif out_missing or not dels:
                o_status = "unavailable"
                o_val = None
            else:
                o_status = "confirmed"
                o_val = tot_out

            cpo = round(spend / o_val, 2) if (o_val is not None and o_val > 0) else None

            tot_num = 0
            tot_den = 0
            sec_pending = False
            sec_missing = False
            for d in dels:
                secs = [s for s in secondaries_by_delivery.get(d.delivery_id, []) if s.reported_on <= request.as_of]
                best_s = select_best_secondary_report(secs, request.secondary_metric, request.as_of)
                if best_s is None:
                    sec_missing = True
                else:
                    evidence_ids.append(best_s.report_id)
                    if best_s.numerator is None:
                        sec_pending = True
                    elif best_s.denominator is None or best_s.denominator == 0:
                        sec_missing = True
                    else:
                        tot_num += best_s.numerator
                        tot_den += best_s.denominator

            if sec_pending:
                s_status = "pending"
                s_rate = None
                meets = None
                s_num_out: Optional[int] = None
                s_den_out: Optional[int] = tot_den if tot_den > 0 else None
            elif sec_missing or tot_den == 0 or not dels:
                s_status = "unavailable"
                s_rate = None
                meets = None
                s_num_out = None
                s_den_out = None
            else:
                s_status = "confirmed"
                s_rate = round((tot_num / tot_den) * 100.0, 2)
                meets = evaluate_secondary_limit(
                    (tot_num / tot_den) * 100.0,
                    request.secondary_operator,
                    request.secondary_limit_pct,
                )
                s_num_out = tot_num
                s_den_out = tot_den

            arm_analyses.append(
                ArmAnalysis(
                    arm_id=arm_id,
                    delivery_ids=d_ids,
                    ad_ids=ad_ids,
                    scope_ids=scope_ids,
                    spend_usd=round(spend, 2),
                    outcomes=o_val,
                    outcome_status=o_status,
                    cpo=cpo,
                    sec_num=s_num_out,
                    sec_den=s_den_out,
                    sec_rate_pct=s_rate,
                    sec_status=s_status,
                    meets_limit=meets,
                    assignment_notes=[r.assignment_method for r in arm_rows],
                    changed_notes=[r.changed_element for r in arm_rows],
                    fixed_notes=[r.held_fixed for r in arm_rows],
                )
            )

        varied, held_fixed, isolated, confounders = _extract_varied_and_fixed(
            valid_rows, ads_by_id, deliveries_by_id, vid_segs_by_del
        )

        # Build evidence-backed finding string
        arm_parts = []
        for a in arm_analyses:
            d_label = "+".join(a.delivery_ids) if (is_poolable or len(a.delivery_ids) == 1) else f"{a.delivery_ids[0]} (unpooled; refill {','.join(a.delivery_ids[1:])} excluded)"
            if a.outcome_status == "confirmed" and a.outcomes is not None:
                p_str = f"${a.spend_usd:g} spend, {a.outcomes} qualifying outcomes (${a.cpo:.2f}/outcome)" if a.cpo is not None else f"${a.spend_usd:g} spend, {a.outcomes} qualifying outcomes"
            else:
                p_str = f"${a.spend_usd:g} spend, outcomes {a.outcome_status}"
            if a.sec_status == "confirmed" and a.sec_rate_pct is not None:
                pass_txt = "meets" if a.meets_limit else "fails"
                s_str = f"{a.sec_rate_pct:.2f}% ({a.sec_num}/{a.sec_den}, {pass_txt} {request.secondary_operator} {request.secondary_limit_pct:g}%)"
            else:
                s_str = f"{request.secondary_metric} {a.sec_status}"
            arm_parts.append(f"{a.arm_id} [{d_label}, {','.join(a.ad_ids)}]: {p_str}; {s_str}")

        finding = " | ".join(arm_parts)
        if confounders:
            finding += " Note: " + " ".join(confounders)
        elif isolated:
            finding += f" Isolated variable: {isolated}."

        results.append(
            AnalyzedABTest(
                comparison_id=comp_id,
                arms=arm_analyses,
                is_poolable=is_poolable,
                confounding_notes=confounders,
                isolated_element=isolated,
                varied=varied,
                held_fixed=held_fixed,
                finding=finding,
                evidence_ids=list(dict.fromkeys(evidence_ids)),
            )
        )
    return results


def parse_test_slot_constraints(
    request: MarketingRequest,
    spec: ParsedRequestSpec,
    ad_limits: List[AdLimit],
) -> Dict[str, object]:
    """Extract test slot pricing, capacity, delivery days, and review days from request + ad_limits."""
    text_sources = [request.question] + [lim.reason for lim in ad_limits if lim.reason]
    combined = "\n".join(text_sources)

    per_arm_cost = spec.test_cost_per_arm_usd
    setup_fee = spec.test_setup_fee_usd or 0.0
    total_cost: Optional[float] = None

    if per_arm_cost is None:
        m_arm = re.search(r"(?:at least|floor is|requires)\s*\$([\d,.]+)\s*(?:of media\s*)?(?:for each|per)\s*arm", combined, re.I)
        if m_arm:
            per_arm_cost = float(m_arm.group(1).replace(",", ""))
    if setup_fee == 0.0:
        m_fee = re.search(r"(?:setup fee|readout setup)\s*(?:is|of)?\s*\$([\d,.]+)|plus a one-time\s*\$([\d,.]+)", combined, re.I)
        if m_fee:
            fee_val = m_fee.group(1) or m_fee.group(2)
            setup_fee = float(fee_val.replace(",", ""))

    if per_arm_cost is not None:
        total_cost = 2.0 * per_arm_cost + setup_fee

    # Check explicit mutually exclusive slot options (e.g. Standard vs Accelerated in Postman)
    slot_matches = list(
        re.finditer(
            r"(Standard|Accelerated)\s+costs\s+\$([\d,.]+)\s+total,\s+needs\s+(\d+)\s+(?:assigned\s+users\s+)?per\s+arm,\s+(?:has|can\s+deliver)\s+(\d+).*?(?:and\s+(?:delivers|has)\s+(\d+)\s+approved\s+unique\s+users\s+per\s+arm\s+in\s+total|and\s+delivers\s+(\d+)\s+per\s+arm\s+per\s+day)",
            combined,
            re.I,
        )
    )
    if "standard costs" in combined.lower() and "accelerated costs" in combined.lower():
        m_rev_d = re.search(r"allow\s+(?:two|(\d+))\s+(?:more\s+)?days\s+after\s+delivery", combined, re.I)
        rev_days = 2 if (m_rev_d and m_rev_d.group(1) is None) else (int(m_rev_d.group(1)) if m_rev_d else 2)
        m_st_d = re.search(r"Start\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})", combined, re.I)
        st_dt = None
        if m_st_d:
            try:
                st_dt = datetime.strptime(f"{request.as_of[:4]} {m_st_d.group(1)} {m_st_d.group(2)}", "%Y %B %d")
            except ValueError:
                st_dt = None

        slot_opts = []
        for name in ("Standard", "Accelerated"):
            pat = rf"{name}\s+costs\s+\$([\d,.]+)\s+total,\s+needs\s+(\d+)\s+(?:assigned\s+users\s+)?per\s+arm.*?(?:(\d+)\s+(?:approved\s+unique\s+users|available)\s+per\s+arm\s+in\s+total).*?(?:(\d+)\s+per\s+arm\s+per\s+day)|{name}\s+costs\s+\$([\d,.]+)\s+total,\s+needs\s+(\d+)\s+(?:assigned\s+users\s+)?per\s+arm.*?can\s+deliver\s+(\d+)\s+per\s+arm\s+per\s+day.*?(\d+)\s+approved\s+unique\s+users\s+per\s+arm"
            mm = re.search(pat, combined, re.I)
            if mm:
                if mm.group(1):
                    cost_v, need_v, avail_v, daily_v = float(mm.group(1)), int(mm.group(2)), int(mm.group(3)), int(mm.group(4))
                else:
                    cost_v, need_v, daily_v, avail_v = float(mm.group(5)), int(mm.group(6)), int(mm.group(7)), int(mm.group(8))
                del_d = math.ceil(need_v / max(1, daily_v))
                res_s = (st_dt + timedelta(days=del_d + rev_days)).strftime("%Y-%m-%d") if st_dt else None
                cap_ok = avail_v >= need_v
                dl_ok = (res_s <= spec.test_result_deadline) if (res_s and spec.test_result_deadline) else True
                slot_opts.append((name, cost_v, need_v, avail_v, daily_v, res_s, cap_ok and dl_ok))
        if slot_opts:
            feasible = [s for s in slot_opts if s[6]]
            chosen = max(feasible, key=lambda s: s[2]) if feasible else slot_opts[0]
            return {
                "per_arm_cost": chosen[1] / 2.0,
                "setup_fee": 0.0,
                "estimated_cost_usd": chosen[1],
                "result_date": chosen[5],
                "fits_deadline": bool(feasible),
                "timing_detail": f"Slot {chosen[0]}: needs {chosen[2]}/arm, avail {chosen[3]}/arm, result {chosen[5]} (feasible={bool(feasible)})",
            }

    # Timing / deadline parsing
    start_date_str: Optional[str] = None
    m_start = re.search(r"(?:test slot is|Start)\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})", combined, re.I)
    if m_start:
        year = request.as_of[:4]
        try:
            dt = datetime.strptime(f"{year} {m_start.group(1)} {m_start.group(2)}", "%Y %B %d")
            start_date_str = dt.strftime("%Y-%m-%d")
        except ValueError:
            pass

    needed_per_arm: Optional[int] = None
    avail_per_arm: Optional[int] = None
    daily_per_arm: Optional[int] = None
    review_days: Optional[int] = None

    m_need = re.search(r"(?:book|needs)\s+(\d+)\s+(?:distinct\s+)?(?:eligible\s+)?(?:recipients|users|per arm)", combined, re.I)
    if m_need:
        needed_per_arm = int(m_need.group(1))
    m_avail = re.search(r"(\d+)\s+(?:approved\s+unique\s+users|available)\s+per\s+arm\s+in\s+total", combined, re.I)
    if m_avail:
        avail_per_arm = int(m_avail.group(1))
    m_daily = re.search(r"(\d+)\s+(?:assigned\s+)?per\s+arm\s+per\s+day", combined, re.I)
    if m_daily:
        daily_per_arm = int(m_daily.group(1))
    m_rev = re.search(r"Allow\s+(?:two|(\d+))\s+(?:more\s+)?days\s+after\s+delivery", combined, re.I)
    if m_rev:
        review_days = 2 if m_rev.group(1) is None else int(m_rev.group(1))

    result_date_str: Optional[str] = None
    timing_detail: Optional[str] = None
    if start_date_str and needed_per_arm and daily_per_arm and review_days is not None:
        del_days = math.ceil(needed_per_arm / daily_per_arm)
        start_dt = datetime.strptime(start_date_str, "%Y-%m-%d")
        res_dt = start_dt + timedelta(days=del_days + review_days)
        result_date_str = res_dt.strftime("%Y-%m-%d")
        cap_ok = avail_per_arm is None or avail_per_arm >= needed_per_arm
        timing_detail = (
            f"Start {start_date_str} + {del_days} delivery day(s) ({needed_per_arm}/{daily_per_arm} per day) "
            f"+ {review_days} review day(s) = {result_date_str}; capacity_ok={cap_ok}"
        )

    fits_deadline: Optional[bool] = None
    if spec.test_result_deadline and result_date_str:
        cap_ok = avail_per_arm is None or needed_per_arm is None or avail_per_arm >= needed_per_arm
        fits_deadline = (result_date_str <= spec.test_result_deadline) and cap_ok

    return {
        "per_arm_cost": per_arm_cost,
        "setup_fee": setup_fee,
        "estimated_cost_usd": total_cost,
        "result_date": result_date_str,
        "fits_deadline": fits_deadline,
        "timing_detail": timing_detail,
    }


def build_proposed_comparison(
    request: MarketingRequest,
    spec: ParsedRequestSpec,
    arms: List[str],
    varied: List[str],
    held_fixed: List[str],
    decision_rule: str,
    unallocated_budget_usd: float,
    ad_limits: List[AdLimit],
) -> ComparisonEntry:
    """Create a ComparisonEntry for a proposed future test with cost & deadline checks."""
    slot_info = parse_test_slot_constraints(request, spec, ad_limits)
    est_cost = slot_info["estimated_cost_usd"]
    avail = round(unallocated_budget_usd, 2) if est_cost is not None else None
    fits_budget = (avail >= est_cost - 1e-6) if (est_cost is not None and avail is not None) else None
    return ComparisonEntry(
        status="proposed",
        comparison_id=None,
        arms=arms,
        varied=varied,
        held_fixed=held_fixed,
        decision_rule=decision_rule,
        estimated_cost_usd=round(est_cost, 2) if isinstance(est_cost, float) else None,
        available_for_test_usd=avail,
        fits_budget=fits_budget,
        fits_deadline=slot_info["fits_deadline"],  # type: ignore[arg-type]
        timing_detail=slot_info["timing_detail"],  # type: ignore[arg-type]
    )
