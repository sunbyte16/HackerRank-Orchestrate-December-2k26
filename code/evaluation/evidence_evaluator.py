"""Independent Evidence Retrieval Evaluator."""

from __future__ import annotations

from typing import Any, Dict, List, Set

from models.schemas import CampaignPlan, MarketingRequest
from tools.database_tools import DatasetRepository


def evaluate_evidence(
    plan: CampaignPlan,
    request: MarketingRequest,
    repo: DatasetRepository,
) -> Dict[str, Any]:
    """Verify retrieved brief, scopes, cutoffs, cross-client isolation, and evidence citations."""
    failures: List[str] = []

    brief = repo.get_campaign_brief(request.campaign_id)
    if brief is None:
        failures.append(f"Missing campaign brief for {request.campaign_id}")

    scopes = repo.get_case_scopes(request.case_id)
    scope_ids = {s.scope_id for s in scopes}
    if not scopes:
        failures.append(f"No case scopes found for {request.case_id}")

    # Verify allocated scopes belong to this case_id
    for alloc in plan.allocations:
        if alloc.scope.scope_id not in scope_ids:
            failures.append(f"Cross-case scope contamination: {alloc.scope.scope_id} not in {request.case_id}")

    # Verify allocated ads belong to this campaign_id and are campaign ads (not peer ads)
    campaign_ads = {a.ad_id: a for a in repo.get_ad_catalog(campaign_id=request.campaign_id)}
    for alloc in plan.allocations:
        ad = campaign_ads.get(alloc.ad_variant_id)
        if ad is None:
            failures.append(f"Cross-campaign ad contamination: {alloc.ad_variant_id} not in {request.campaign_id}")
        elif ad.ad_source != "campaign":
            failures.append(f"Allocated peer ad {alloc.ad_variant_id} instead of client campaign ad")

    # Verify no cited evidence_refs are post-cutoff or unknown
    if not plan.evidence_refs:
        failures.append("No evidence_refs cited.")
    else:
        dels = repo.get_delivery_performance(list(scope_ids))
        del_ids = [d.delivery_id for d in dels]
        outs = {o.report_id: o for o in repo.get_outcome_reports(del_ids)}
        secs = {s.report_id: s for s in repo.get_secondary_metrics(del_ids)}
        lims = {l.limit_id: l for l in repo.get_ad_limits(list(scope_ids), latest_only=False)}
        ab_rows = repo.get_completed_ab_tests(del_ids)
        segs = {v.segment_report_id: v for v in repo.get_video_segment_metrics(del_ids)}
        del_map = {d.delivery_id: d for d in dels}

        for ref in plan.evidence_refs:
            sid = ref.source_id
            if sid in outs and outs[sid].reported_on > request.as_of:
                failures.append(f"Post-cutoff outcome report cited: {sid} ({outs[sid].reported_on} > {request.as_of})")
            elif sid in secs and secs[sid].reported_on > request.as_of:
                failures.append(f"Post-cutoff secondary report cited: {sid} ({secs[sid].reported_on} > {request.as_of})")
            elif sid in lims and (lims[sid].reported_on > request.as_of or lims[sid].effective_on > request.as_of):
                failures.append(f"Post-cutoff ad_limit cited: {sid}")
            elif sid in ab_rows and any(r.reported_on > request.as_of for r in ab_rows[sid]):
                failures.append(f"Post-cutoff ab_test cited: {sid}")
            elif sid in segs and segs[sid].reported_on > request.as_of:
                failures.append(f"Post-cutoff video_segment cited: {sid}")
            elif sid in del_map and del_map[sid].delivery_date > request.as_of:
                failures.append(f"Post-cutoff delivery cited: {sid}")

    verdict = "PASS" if not failures else "FAIL"
    return {"verdict": verdict, "failures": failures}
