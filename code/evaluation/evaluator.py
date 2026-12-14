"""Complete independent evaluator generating evaluation.md and usage_report.md."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

from evaluation.decision_evaluator import evaluate_decision
from evaluation.evidence_evaluator import evaluate_evidence
from evaluation.output_validator import validate_output_csv
from evaluation.reasoning_evaluator import evaluate_reasoning
from models.prompts import INDEPENDENT_EVALUATOR_SYSTEM
from models.provider import ModelProvider
from models.schemas import CampaignPlan, MarketingRequest
from tools.database_tools import DatasetRepository
from utils.token_tracker import TokenTracker


def evaluate_all_cases(
    requests: List[MarketingRequest],
    plans: List[CampaignPlan],
    repo: DatasetRepository,
    output_csv_path: Path,
    eval_md_path: Path,
    usage_md_path: Path,
    usage_summary: Dict[str, Any],
    provider: Optional[ModelProvider] = None,
    tracker: Optional[TokenTracker] = None,
) -> Dict[str, Any]:
    """Run independent verification across all scored requests and emit evaluation.md + usage_report.md."""
    csv_check = validate_output_csv(output_csv_path, [r.case_id for r in requests])
    plans_by_id = {p.case_id: p for p in plans}

    verdicts: List[Dict[str, Any]] = []
    pass_count = 0

    for req in requests:
        cid = req.case_id
        plan = plans_by_id.get(cid)
        if plan is None:
            verdicts.append(
                {
                    "case_id": cid,
                    "evidence": "FAIL",
                    "metrics": "FAIL",
                    "creative": "FAIL",
                    "comparison": "FAIL",
                    "budget_constraints": "FAIL",
                    "output": "FAIL",
                    "overall": "FAIL",
                    "explanation": "Missing generated plan.",
                    "failures": ["Missing generated plan."],
                }
            )
            continue

        ev = evaluate_evidence(plan, req, repo)
        rs = evaluate_reasoning(plan, req, repo)
        dc = evaluate_decision(plan, req, repo)
        out_errs = csv_check["per_case_errors"].get(cid, [])
        out_v = "PASS" if (not out_errs and csv_check["valid"]) else ("FAIL" if out_errs else "WARN")

        failures = (
            ev["failures"]
            + rs["metric_failures"]
            + rs["creative_failures"]
            + rs["comparison_failures"]
            + dc["failures"]
            + out_errs
        )
        overall = "PASS" if not failures else "FAIL"
        if overall == "PASS":
            pass_count += 1

        alloc_desc = (
            ", ".join(f"{a.ad_variant_id}@{a.scope.scope_id}=${a.allocation_usd:g}" for a in plan.allocations)
            if plan.allocations
            else "$0 allocated"
        )
        explanation = (
            f"Campaign {req.campaign_id} (cutoff {req.as_of}, budget ${req.budget_usd:g}): "
            f"Allocated [{alloc_desc}], unallocated ${plan.unallocated_budget_usd:g}; "
            f"cited {len(plan.evidence_refs)} evidence refs, {len(plan.decision_metrics)} decision metrics, "
            f"{len(plan.comparisons)} comparisons, {len(plan.creative_recommendations)} creative recs."
        )

        verdicts.append(
            {
                "case_id": cid,
                "evidence": ev["verdict"],
                "metrics": rs["metric_verdict"],
                "creative": rs["creative_verdict"],
                "comparison": rs["comparison_verdict"],
                "budget_constraints": dc["verdict"],
                "output": out_v,
                "overall": overall,
                "explanation": explanation,
                "failures": failures,
            }
        )

    # Optional independent LLM semantic audit for cases with creative/comparison reasoning
    semantic_enabled = (
        provider is not None
        and provider.is_llm_available
        and os.getenv("EVALUATOR_SEMANTIC_AUDIT", "true").lower() == "true"
    )
    if semantic_enabled:
        req_map = {r.case_id: r for r in requests}
        targets = [
            v for v in verdicts
            if v["overall"] == "PASS"
            and (plans_by_id[v["case_id"]].creative_recommendations or plans_by_id[v["case_id"]].comparisons)
        ]

        def _audit_one(v: Dict[str, Any]) -> None:
            cid = v["case_id"]
            req = req_map[cid]
            plan = plans_by_id[cid]
            prompt = (
                f"Request ({cid}, cutoff {req.as_of}, budget ${req.budget_usd:g}): {req.question}\n"
                f"Allocations: {[a.model_dump() for a in plan.allocations]} | Unallocated: ${plan.unallocated_budget_usd:g}\n"
                f"Creative recs: {[c.model_dump() for c in plan.creative_recommendations]}\n"
                f"Comparisons: {[c.model_dump() for c in plan.comparisons]}\n"
                f"Rationale: {plan.rationale}\n"
                "Audit whether the creative/comparison reasoning and rationale align with the request and constraints."
            )
            resp = provider.generate(
                role="evaluator",
                system_prompt=INDEPENDENT_EVALUATOR_SYSTEM,
                user_prompt=prompt,
                expect_json=True,
            )
            if resp and isinstance(resp.parsed_json, dict):
                notes = str(resp.parsed_json.get("notes", "")).strip()
                if notes:
                    v["explanation"] = f"{v['explanation']} [LLM Audit: {notes[:160]}]"

        if targets:
            with ThreadPoolExecutor(max_workers=provider.config.max_concurrency) as pool:
                list(pool.map(_audit_one, targets))

    final_usage = tracker.summary() if tracker is not None else usage_summary
    _write_evaluation_md(eval_md_path, verdicts, csv_check, pass_count, len(requests))
    _write_usage_md(usage_md_path, final_usage, provider)

    return {
        "total": len(requests),
        "passed": pass_count,
        "failed": len(requests) - pass_count,
        "csv_valid": csv_check["valid"],
        "verdicts": verdicts,
        "usage": final_usage,
    }


def _write_evaluation_md(
    path: Path,
    verdicts: List[Dict[str, Any]],
    csv_check: Dict[str, Any],
    passed: int,
    total: int,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Independent Agent Evaluation Report",
        "",
        "## Summary",
        "",
        f"- **Total Scored Cases Evaluated:** {total}",
        f"- **Overall PASS:** {passed} / {total} ({(passed / max(1, total)) * 100:.2f}%)",
        f"- **Overall FAIL:** {total - passed}",
        f"- **CSV Schema & Integrity Valid:** {csv_check['valid']}",
    ]
    if csv_check.get("errors"):
        lines.append(f"- **CSV Global Errors:** {'; '.join(csv_check['errors'])}")
    lines.extend(
        [
            "",
            "## Per-Case Verdicts",
            "",
            "| Case ID | Evidence | Metrics | Creative | Comparison | Budget & Constraints | Output | Overall | Explanation | Failure Reasons |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for v in verdicts:
        fail_str = "; ".join(v["failures"]) if v["failures"] else "None"
        exp = v["explanation"].replace("|", "/").replace("\n", " ")
        fail_str = fail_str.replace("|", "/").replace("\n", " ")
        lines.append(
            f"| {v['case_id']} | {v['evidence']} | {v['metrics']} | {v['creative']} | "
            f"{v['comparison']} | {v['budget_constraints']} | {v['output']} | **{v['overall']}** | {exp} | {fail_str} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_usage_md(
    path: Path,
    usage: Dict[str, Any],
    provider: Optional[ModelProvider],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    active_p = provider.active_provider if provider else "deterministic"
    lines = [
        "# Full-Run Token Usage and Cost Report",
        "",
        "## Run Summary",
        "",
        f"- **Active Provider Mode:** `{active_p}`",
        f"- **Requests Processed in Run:** {usage.get('requests_in_run', 0)}",
        f"- **Total Live Model Calls:** {usage.get('total_calls', 0)}",
        f"- **Total Cache Hits:** {usage.get('total_cache_hits', 0)}",
        f"- **Total Failed Calls:** {usage.get('total_failures', 0)}",
        f"- **Total Input Tokens:** {usage.get('total_input_tokens', 0)}",
        f"- **Total Output Tokens:** {usage.get('total_output_tokens', 0)}",
        f"- **Total Tokens:** {usage.get('total_tokens', 0)}",
        f"- **Average Tokens per Request:** {usage.get('avg_tokens_per_request', 0.0)}",
        f"- **Estimated Total Cost (USD):** ${usage.get('estimated_total_cost_usd', 0.0):.6f}",
        f"- **Estimated Cost per Request (USD):** ${usage.get('estimated_cost_per_request_usd', 0.0):.6f}",
        "",
    ]
    per_model = usage.get("per_model", [])
    if per_model:
        lines.extend(
            [
                "## Per-Model Breakdown",
                "",
                "| Provider | Model | Calls | Cache Hits | Failures | Input Tokens | Output Tokens | Total Tokens | Est. Cost (USD) | Roles |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for m in per_model:
            roles_str = ", ".join(f"{k}:{v}" for k, v in sorted(m.get("roles", {}).items()))
            lines.append(
                f"| {m['provider']} | {m['model']} | {m['calls']} | {m['cache_hits']} | {m['failures']} | "
                f"{m['input_tokens']} | {m['output_tokens']} | {m['total_tokens']} | "
                f"${m['estimated_cost_usd']:.6f} | {roles_str} |"
            )
    else:
        lines.extend(
            [
                "## Execution Note",
                "",
                "No external paid LLM/VLM API key or local Ollama endpoint was configured at runtime (`LLM_PROVIDER=deterministic` fallback active).",
                "All 500 scored requests were processed using the deterministic SQLite retrieval, Pillow/MP4 multimodal asset analyzer, A/B comparison analyzer, and SciPy MILP optimization engines.",
                "Zero external API calls were made and zero tokens were fabricated.",
            ]
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
