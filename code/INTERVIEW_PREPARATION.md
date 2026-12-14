# Technical Interview Preparation — HackerRank Orchestrate December 2026

## Solution Overview

This document explains the architecture, engineering trade-offs, mathematical guarantees, multimodal inspection, and evaluation design of our autonomous marketing budget optimization agent (`code/`). Every claim below reflects what is directly implemented and verified in this codebase.

---

## System & Engineering Summary

- **Problem**: Allocate remaining campaign budgets across 500 scored requests and 30 client campaigns (`dataset/marketing_requests.csv`), optimizing each client's primary objective (`cost_per_outcome`, `max_confirmed_outcomes`, `net_value`) while strictly enforcing secondary metric protection limits, scope eligibility, spend caps, temporal reporting cutoffs (`as_of`), creative trafficking handoffs, and A/B comparison logic.
- **Agent Orchestration**: Eight modular agents (`RequestUnderstandingAgent`, `CampaignIntelligenceAgent`, `ScopeEligibilityAgent`, `PerformanceIntelligenceAgent`, `CreativeIntelligenceAgent`, `ComparisonAnalysisAgent`, `BudgetOptimizationAgent`, `CampaignPlanningAgent`) communicate via typed Pydantic v2 schemas and a shared `EvidenceLedger`.
- **Database Retrieval**: Read-only SQLite URI connections (`?mode=ro`) with thread-local pooling and cached campaign briefs/ad catalogs (`tools/database_tools.py`), preventing cross-client contamination and enforcing `reported_on <= as_of` and `effective_on <= as_of`.
- **Multimodal Creative Inspection**: Dual-mode inspection (`tools/creative_tools.py`, `intelligence/creative_intelligence.py`) combining `Pillow`/`NumPy` image visual statistics, `OpenCV` `.mp4` keyframe extraction anchored to `video_segment_metrics` windows, pure-Python `mvhd` duration parsing, script/language detection, CTA checks, and optional Vision-Language Model (VLM) analysis.
- **Optimization**: `scipy.optimize.milp` (`intelligence/budget_optimizer.py`) solves exact constrained allocations over continuous spend variables and binary indivisible-block indicators, guaranteeing `sum(allocations_usd) + unallocated_budget_usd == budget_usd`.
- **Evaluation**: Independent 6-dimension verifier (`code/evaluation/`) checks evidence retrieval, metric arithmetic, creative claims, A/B comparisons, budget/constraint compliance, and CSV/JSON schema validity across all 500 cases (`evaluation/evaluation.md` and `evaluation/usage_report.md`).

---

## 30 Technical Interview Questions & Honest Answers

### 1. Why did you build an agent instead of a traditional ML model?
Traditional supervised ML models require stationary feature vectors and historical target labels to predict a scalar score, whereas each request in this challenge is a heterogeneous decision problem with natural-language constraints, temporal cutoffs (`as_of`), conditional A/B comparisons, creative trafficking handoffs, and hard operational caps. An evidence-driven agent dynamically queries relational SQLite tables, inspects text/image/video assets, checks temporal validity, and solves a constrained MILP optimization problem tailored to each case.

### 2. How does your agent retrieve campaign evidence?
`DatasetRepository` (`code/tools/database_tools.py`) retrieves the client brief via `campaign_id`, fetches eligible/ineligible scopes via `case_id` from `case_scopes.sqlite`, queries `delivery_report.sqlite` by `scope_id` (`delivery_date <= as_of`), joins `outcome_reports.sqlite`, `secondary_reports.sqlite`, `video_segment_metrics.sqlite`, and `ab_tests.sqlite` by `delivery_id` (`reported_on <= as_of`), and retrieves `ad_limits.sqlite` (`effective_on <= as_of AND reported_on <= as_of`).

### 3. How do you prevent cross-client data leakage?
1. `ScopeEligibilityAgent` queries `case_scopes` strictly by `request.case_id`.
2. `PerformanceIntelligenceAgent` only evaluates deliveries inside `eligible == 1` scopes where `ad.campaign_id == request.campaign_id` and `ad.ad_source == 'campaign'`.
3. Peer ads (`ad_source == 'peer'`) and externally referenced `delivery_XXXX` extracts are isolated in `referenced_deliveries` for benchmark commentary only and never enter the optimization pool.
4. `evidence_evaluator.py` independently verifies zero cross-case scope or cross-campaign ad contamination.

### 4. How do you handle incomplete or delayed reporting?
In `intelligence/metric_engine.py`, any outcome report with `count IS NULL` or secondary report with `numerator IS NULL` (where `settles_on > as_of`) is assigned `status: "pending"` and JSON `value: null` (with `meets_limit: null`). Missing reports or zero denominators receive `status: "unavailable"`. Pending reports are never treated as zero and never allowed to justify budget allocation.

### 5. How do you distinguish clicks from qualifying outcomes?
Clicks and top-of-funnel events (`stage == 'funnel'`, such as `attributed_new_install`, `kit_request_started`, `outbound_click`) are stored separately in `funnel_counts`. `select_best_outcome_report` strictly filters `stage == 'outcome'` AND `event == request.success_event`, and also excludes operational/provisional dashboard snapshots (`is_provisional_outcome_report`) whenever signed/reconciled outcome reports exist.

### 6. How do you calculate cost per outcome and net value?
- For `cost_per_outcome`: `total_spend_usd / qualifying_outcomes` using the confirmed outcome count for that `(ad_id, scope_id)` delivery group (never dividing by clicks or funnel starts).
- For `net_value`: `(qualifying_outcomes * (contribution_per_outcome - incentive_cost)) - total_spend_usd`, supporting both request-level `outcome_value_usd` and per-ad signed contributions parsed from the question text or `ad_limits.reason`. For full-budget reservation alternatives, it projects `floor(reservation_price * (outcomes / spend))` whole outcomes before subtracting media cost.

### 7. How do you enforce secondary metric constraints?
`evaluate_secondary_limit` evaluates the exact unrounded percentage `(numerator / denominator) * 100.0` against `request.secondary_operator` (`<=`, `<`, `>=`, `>`, `==`) and `request.secondary_limit_pct` (with only a `1e-9` floating-point tolerance). Candidates must have `secondary_status == "confirmed"` AND `meets_limit is True` to enter the MILP optimizer; `False` or `None` (`pending`/`unavailable`) candidates are excluded deterministically.

### 8. How do you analyze completed A/B tests?
`analyze_ab_tests` (`code/intelligence/ab_testing.py`) groups `ab_tests.sqlite` rows by `comparison_id` (`reported_on <= as_of`), joins each arm's assigned deliveries to their outcome and secondary reports up to `as_of`, computes per-arm spend, CPO, and secondary limit compliance, and extracts `varied` and `held_fixed` attributes.

### 9. How do you avoid false causal attribution and invalid pooling in A/B tests?
Two explicit safeguards exist in `ab_testing.py`:
1. **Confounded element isolation**: `isolated_element` is set only when a single variable changed (`len(varied) == 1`) and no confounding markers exist. When multiple elements changed simultaneously (e.g., flavor and cup composition in `ab-test_32`), it explicitly warns that credit belongs to the full ad rather than one element.
2. **Multi-delivery arm poolability**: When an arm has multiple deliveries, `NON_POOLABLE_MARKERS` checks `assignment_method` for unlinked rosters, automatic audience expansion, repeat shoppers, or household overlap (`ab-test_52`, `219`, `541`, `596`). Only deduplicated, disjoint-subject rosters (`ab-test_107`, `161`, `355`, `412`, `449`, `457`, `565`, `638`, `639`) are pooled.

### 10. How do you inspect images and videos?
`tools/creative_tools.py` inspects:
- **Images/Carousels**: Counts attached files (`len(ad.media_files)`), computes resolution, aspect ratio, RGB channel means, brightness, and dark/light pixel fractions using `Pillow` and `NumPy`.
- **Videos**: Parses `.mp4` `mvhd` boxes for duration, joins `video_segment_metrics.sqlite` to compute per-segment CTA click-through rates (`cta_clicks / playbacks_at_start * 100`) and playback retention, and uses `OpenCV` (`cv2.VideoCapture`) to extract keyframes specifically from the delivery's played `[segment_start_ms, segment_end_ms]` window.
- **VLM Integration**: When an API key is configured, images or extracted keyframes are passed via base64 to the configured Vision-Language Model (`CREATIVE_INSPECTION_SYSTEM`) for semantic visual verification.

### 11. How do you optimize campaign budgets?
`optimize_budget` (`code/intelligence/budget_optimizer.py`) formulates a Mixed-Integer Linear Program via `scipy.optimize.milp`:
- Maximizes `sum(efficiency_i * x_i)` subject to `sum(x_i) <= budget_usd`, shared per-scope constraints `sum_{i in scope} x_i <= scope.max_spend_usd`, per-ad caps `x_i <= ad_limit.max_spend_usd`, and binary equality constraints `x_i - price_i * y_j = 0` (`y_j in {0, 1}`) for indivisible full-block bookings.
- Full-budget mutually exclusive reservations select at most one positive-net-value placement.

### 12. Why might unallocated budget be the correct decision?
When eligible scopes hit their `max_spend_usd` caps, an ad hits its stock/fulfillment `ad_limit`, all remaining candidates fail or have `pending` secondary metrics (`meets_limit` is `False` or `None`), an indivisible block exceeds remaining funds, or `net_value` is non-positive, spending more would violate client constraints or destroy economic value. Leaving unsupported funds in `unallocated_budget_usd` is therefore optimal and preserves `alloc + unalloc = budget`.

### 13. How do you validate model-generated recommendations and outputs?
No LLM output is ever trusted to override hard constraints. Every `CampaignPlan` passes through deterministic validators (`tools/validation_tools.py`) checking budget reconciliation, scope eligibility, spend caps, secondary limit compliance, and `EvidenceLedger` source ID verification before export. `output_validator.py` then validates UTF-8, LF line endings, header order, 500 unique `case_id`s, and compact single-line JSON arrays.

### 14. How do you evaluate the complete agent?
`code/evaluation/evaluator.py` runs independently across all 500 cases and emits per-case verdicts in `evaluation/evaluation.md` across 6 axes: Evidence Retrieval, Metric Correctness, Creative Reasoning, Comparison Reasoning, Budget & Constraints, and Output Validation (plus optional LLM semantic audit when configured).

### 15. How do you track tokens and model costs?
`TokenTracker` (`code/utils/token_tracker.py`) maintains thread-safe per-`(provider, model)` call counts, cache hits, failures, input/output tokens, and estimated USD cost using `MODEL_PRICING_PER_1M`, writing `evaluation/usage_report.md` from the exact run that generated `output.csv`.

### 16. How do you handle model failures and offline environments?
`ModelProvider` (`code/models/provider.py`) implements exponential backoff retries, timeouts, and disk caching (`DiskCache`). If no API key or local Ollama server is available (or if an API call fails after retries), it degrades cleanly to `deterministic` mode without fabricating model calls or token counts.

### 17. How do you ensure reproducibility?
- Read-only SQLite URI connections never mutate `dataset/`.
- Deterministic `LLM_TEMPERATURE=0.0`, deterministic MILP solver, sorted query ordering, and disk caching (`DiskCache`).
- Single-command reproduction via `python code/main.py` and `python -m pytest code/tests -v`.

### 18. How do you handle temporal versioning in `ad_limits` and `outcome_reports`?
Both tables contain historical provisional rows, signed active rows, and post-cutoff future proposals (`effective_on > as_of` or `reported_on > as_of`). We filter strictly by `<= as_of`, discard provisional/operational dashboard exports when signed outcome reports exist, and take the latest `(effective_on, reported_on)` active `ad_limit` per `(scope_id, ad_id)`.

### 19. How do you handle creative trafficking handoffs where two ads share the same media file?
In several campaigns (e.g., Starbucks, Lovable, AT&T, Samsung, GitHub), two `ad_id`s point to the exact same `.mp4` file in `ads.sqlite`, while `video_segment_metrics` records different played `[segment_start_ms, segment_end_ms]` windows per `delivery_id`. Our `CreativeIntelligenceAgent` passes each delivery's specific `video_segment_metrics` to `inspect_video_creative`, extracting keyframes from that exact window and checking duration/window bounds against `ad_limits.reason`.

### 20. What makes your architecture different from a rule-based recommendation engine?
Rather than hardcoding case rules or heuristics, the system decomposes the problem into specialized autonomous agents with typed tool interfaces, executes constrained MILP optimization, performs computer-vision/multimodal asset inspection, evaluates experimental validity (pooling & confounders), enforces an auditable citation ledger, and verifies every decision through an independent evaluator.

### 21. How do you prevent `pending` secondary reports from being treated as `0%` failures?
In `metric_engine.py`, `best_sec.numerator is None` sets `secondary_status = "pending"`, `value = None` (serialized as JSON `null`), and `meets_limit = None`. Only confirmed reports with `denominator > 0` and `numerator is not None` can receive numeric `0.0` (e.g., `0 of 30 = 0.0%` in `case_24`).

### 22. How do you handle multi-image carousel creatives vs single-image placements?
`ads.sqlite` stores carousel `media_path` entries as newline-separated paths. `DatabaseRepository._load_all_ads` splits `media_path` into `media_files: List[str]`, allowing `creative_tools.py` to inspect all carousel images and `creative_intelligence.py` to enforce single-image vs swipe-gallery trafficking requirements.

### 23. How do you price and schedule proposed future A/B tests?
`parse_test_slot_constraints` extracts per-arm media minimums (`2 * per_arm_cost + one_time_setup_fee`), compares `estimated_cost_usd` against `available_for_test_usd = unallocated_budget_usd` (`fits_budget`), and calculates `result_date = start_date + ceil(needed_per_arm / daily_per_arm) + review_days` to check `fits_deadline` and recipient capacity.

### 24. How do you handle `max_confirmed_outcomes` vs `cost_per_outcome` vs `net_value`?
- `cost_per_outcome` and `max_confirmed_outcomes` both maximize expected confirmed qualifying outcomes `sum((outcomes_i / spend_i) * x_i)` under budget and cap constraints (equivalent to prioritizing lowest CPO placements first).
- `net_value` maximizes expected net dollar return `sum(((outcomes_i / spend_i) * (contrib_i - incentive) - 1.0) * x_i)` and rejects any placement with non-positive net contribution.

### 25. Why did you choose SciPy MILP over a simple greedy heuristic?
A greedy allocator can fail when indivisible full-block bookings (`x_i in {0, price_i}`) interact with shared scope caps or total budget (e.g., choosing between one expensive indivisible block vs two smaller placements that yield more total outcomes). MILP guarantees global optimality across all linear and binary constraints, with a greedy fallback only if the solver ever reports non-convergence.

### 26. How do you handle language comparisons in A/B tests and trafficking?
`detect_copy_language` identifies Unicode script ranges (e.g., Telugu, Devanagari, CJK, Latin/English) in `ad_copy` and compares them against `scope.language`, `scope.audience` (`Preferred language: ...`), and `ad_limits` trafficking sign-offs (`case_388`, `ab-test_638`).

### 27. How do you isolate errors during a 500-case batch run?
`main.py` executes requests via a `ThreadPoolExecutor` with per-case `try/except` isolation, appends each finished `CampaignPlan` to a JSONL checkpoint (`--resume`), and falls back to a safe zero-allocation plan on unexpected errors so one bad record never corrupts the remaining 499 cases.

### 28. How did you use the 37 sample requests without overfitting or hardcoding?
We used `sample_marketing_requests.csv` and `sample_output.csv` strictly in `tests/test_output.py` as an automated regression benchmark to discover general structural bugs (such as distinguishing `"stress-test"`/`"test-mode"` from genuine A/B test proposals) without ever hardcoding case IDs or sample answers in `code/agents/` or `code/intelligence/`.

### 29. What are the main limitations of your current system?
1. In the current environment where no paid LLM/VLM API key or Ollama server is configured, `ModelProvider` runs in `deterministic` fallback mode, so open-ended visual descriptions rely on `Pillow`/`OpenCV`/`NumPy` visual statistics, `.mp4` duration, and `video_segment_metrics` rather than free-form VLM scene captions.
2. Natural-language constraint extraction in `RequestUnderstandingAgent` uses structured regex patterns when offline; adding a configured LLM key enables full semantic parsing and rationale phrasing.

### 30. What would you improve with more development time?
1. Run the full pipeline with a live VLM (`gemini-2.5-flash` or `gpt-4o-mini`) + OCR (`tesseract`/EasyOCR) to cross-verify embedded text inside all 85 images and video frames.
2. Add Bayesian / Wilson confidence intervals on historical outcome conversion rates in `budget_optimizer.py` so small-sample placements are penalized under uncertainty.
3. Add an interactive Streamlit/HTML audit viewer to inspect per-case `decision_metrics_json` and extracted video keyframes side-by-side.
