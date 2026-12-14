"""Main entry point for the Evidence-Driven Autonomous Marketing Budget Optimization Agent."""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional

CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agents.planning_agent import CampaignPlanningAgent
from config import AppConfig, get_config
from evaluation.evaluator import evaluate_all_cases
from models.provider import ModelProvider
from models.schemas import CampaignPlan, MarketingRequest
from tools.csv_tools import export_predictions_csv, load_marketing_requests
from tools.database_tools import DatasetRepository
from utils.cache import DiskCache
from utils.logging_utils import setup_logger
from utils.token_tracker import TokenTracker


def run_pipeline(
    cfg: AppConfig,
    input_csv: Path,
    output_csv: Path,
    run_eval: bool = True,
    max_cases: Optional[int] = None,
    resume: bool = False,
) -> Dict[str, object]:
    logger = setup_logger("orchestrate", log_file=cfg.cache_dir / "run.log")
    requests = load_marketing_requests(input_csv)
    if max_cases is not None:
        requests = requests[:max_cases]

    repo = DatasetRepository(cfg.dataset_dir)
    tracker = TokenTracker()
    tracker.set_requests_processed(len(requests))
    cache = DiskCache(cfg.cache_dir, enabled=cfg.models.enable_cache)
    provider = ModelProvider(cfg.models, tracker=tracker, cache=cache)

    logger.info(
        "Starting run: requests=%d, provider=%s, output=%s",
        len(requests),
        provider.active_provider,
        output_csv,
    )

    completed_plans: Dict[str, CampaignPlan] = {}
    if resume and cfg.checkpoint_path.exists():
        for line in cfg.checkpoint_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    p = CampaignPlan.model_validate_json(line)
                    completed_plans[p.case_id] = p
                except Exception:
                    pass
        logger.info("Resumed %d completed plans from checkpoint.", len(completed_plans))

    pending_reqs = [r for r in requests if r.case_id not in completed_plans]

    def _process_one(req: MarketingRequest) -> CampaignPlan:
        agent = CampaignPlanningAgent(
            repo=repo,
            dataset_dir=cfg.dataset_dir,
            cache_dir=cfg.cache_dir,
            provider=provider,
            budget_tolerance=cfg.budget_tolerance_usd,
        )
        return agent.run(req)

    cfg.trace_dir.mkdir(parents=True, exist_ok=True)
    cfg.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)

    workers = cfg.models.max_concurrency if provider.is_llm_available else 4
    errors: List[str] = []

    if pending_reqs:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            fut_map = {pool.submit(_process_one, req): req for req in pending_reqs}
            for fut in as_completed(fut_map):
                req = fut_map[fut]
                try:
                    plan = fut.result()
                    completed_plans[req.case_id] = plan
                    with open(cfg.checkpoint_path, "a", encoding="utf-8") as ck:
                        ck.write(plan.model_dump_json() + "\n")
                except Exception as exc:
                    err_msg = f"{req.case_id}: {exc}"
                    errors.append(err_msg)
                    logger.exception("Failed processing %s", req.case_id)
                    # Safe zero-allocation fallback plan for error isolation
                    completed_plans[req.case_id] = CampaignPlan(
                        case_id=req.case_id,
                        allocations=[],
                        unallocated_budget_usd=round(req.budget_usd, 2),
                        rationale=f"Held ${req.budget_usd:g} unallocated due to processing error: {exc}",
                        trace={"error": str(exc)},
                    )

    # Preserve exact input request ordering
    ordered_plans = [completed_plans[r.case_id] for r in requests]

    # Save scored agent traces (for code.zip inclusion)
    traces_jsonl = cfg.trace_dir / "agent_traces.jsonl"
    with open(traces_jsonl, "w", encoding="utf-8", newline="\n") as tf:
        for p in ordered_plans:
            tf.write(json.dumps(p.trace, ensure_ascii=False) + "\n")

    export_predictions_csv(ordered_plans, output_csv)
    logger.info("Wrote %d campaign plans to %s", len(ordered_plans), output_csv)

    usage_summary = tracker.summary()
    (cfg.eval_dir / "usage_summary.json").parent.mkdir(parents=True, exist_ok=True)
    (cfg.eval_dir / "usage_summary.json").write_text(
        json.dumps(usage_summary, indent=2), encoding="utf-8"
    )

    eval_result = None
    if run_eval:
        eval_result = evaluate_all_cases(
            requests=requests,
            plans=ordered_plans,
            repo=repo,
            output_csv_path=output_csv,
            eval_md_path=cfg.eval_dir / "evaluation.md",
            usage_md_path=cfg.eval_dir / "usage_report.md",
            usage_summary=usage_summary,
            provider=provider,
            tracker=tracker,
        )
        if eval_result.get("usage"):
            usage_summary = eval_result["usage"]
            (cfg.eval_dir / "usage_summary.json").write_text(
                json.dumps(usage_summary, indent=2), encoding="utf-8"
            )
        logger.info(
            "Evaluation result: %d/%d PASSED | CSV valid=%s",
            eval_result["passed"],
            eval_result["total"],
            eval_result["csv_valid"],
        )

    repo.close_thread_connections()
    return {
        "processed": len(ordered_plans),
        "errors": errors,
        "usage": usage_summary,
        "evaluation": eval_result,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="HackerRank Orchestrate Dec 2026 Marketing Agent")
    parser.add_argument("--input", type=Path, default=None, help="Input CSV path")
    parser.add_argument("--output", type=Path, default=None, help="Output CSV path")
    parser.add_argument("--sample", action="store_true", help="Run against sample_marketing_requests.csv")
    parser.add_argument("--max-cases", type=int, default=None, help="Optional limit on number of cases")
    parser.add_argument("--no-eval", action="store_true", help="Skip running independent evaluator")
    parser.add_argument("--resume", action="store_true", help="Resume from checkpoint if present")
    args = parser.parse_args()

    cfg = get_config()
    if args.sample:
        input_csv = args.input or (cfg.dataset_dir / "sample_marketing_requests.csv")
        output_csv = args.output or (cfg.code_dir / ".cache" / "sample_predictions.csv")
    else:
        input_csv = args.input or (cfg.dataset_dir / "marketing_requests.csv")
        output_csv = args.output or cfg.output_csv_path

    res = run_pipeline(
        cfg=cfg,
        input_csv=input_csv,
        output_csv=output_csv,
        run_eval=not args.no_eval,
        max_cases=args.max_cases,
        resume=args.resume,
    )
    if res["errors"]:
        print(f"Completed with {len(res['errors'])} errors.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
