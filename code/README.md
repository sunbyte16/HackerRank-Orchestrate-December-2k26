<div align="center">

# 🎯 Autonomous Marketing Budget Optimization Agent (`code/`)
### HackerRank Orchestrate — December 2026: *"Are the Campaigns Working?"*

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![SciPy MILP](https://img.shields.io/badge/Optimization-SciPy%20MILP-8CAAE6?style=for-the-badge&logo=scipy&logoColor=white)](https://scipy.org/)
[![OpenCV](https://img.shields.io/badge/Multimodal-OpenCV%20%2B%20Pillow-5C3EE8?style=for-the-badge&logo=opencv&logoColor=white)](https://opencv.org/)
[![Pytest](https://img.shields.io/badge/Tests-12%2F12%20Passed-2ea043?style=for-the-badge&logo=pytest&logoColor=white)](./tests)
[![Evaluation](https://img.shields.io/badge/Evaluator-500%2F500%20PASS-2ea043?style=for-the-badge)](./evaluation/evaluation.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](./LICENSE)

**Crafted By 𝕊𝕦𝕟𝕚𝕝 𝕊𝕙𝕒𝕣𝕞𝕒**

[![GitHub](https://img.shields.io/badge/GitHub-%40sunbyte16-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/sunbyte16)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-Sunil%20Kumar-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/sunil-kumar-bb88bb31a/)
[![Portfolio](https://img.shields.io/badge/Portfolio-Live%20Site-00C7B7?style=for-the-badge&logo=netlify&logoColor=white)](https://lively-dodol-cc397c.netlify.app)

</div>

---

## 📌 Solution Overview

This `code/` package contains the complete runnable agent, retrieval tools, multimodal creative analyzer, A/B testing engine, SciPy MILP budget optimizer, independent 6-axis evaluator, and automated test suite solving **HackerRank Orchestrate — December 2026** across all **500 scored requests** and **30 client campaigns**.

---

## 🖼️ Visual Screenshots

| System Architecture | 500-Request Analytics |
| :---: | :---: |
| ![Architecture](./images/architecture_overview.png) | ![Analytics](./images/budget_analytics.png) |

| Multimodal Creative Inspection | Execution & Evaluation Output |
| :---: | :---: |
| ![Creative Inspection](./images/multimodal_creative_pipeline.png) | ![Tests & Eval](./images/test_and_eval_run.png) |

---

## 🏗️ Architecture & Workflow Diagrams

### Multi-Agent Orchestration

```mermaid
flowchart TD
    REQ["Marketing Request (CSV)"] --> A1["1. Request Understanding Agent"]
    A1 --> A2["2. Campaign Intelligence Agent (Briefs)"]
    A2 --> A3["3. Scope & Eligibility Agent (Scopes + Ad Limits)"]
    A3 --> A4["4. Performance Intelligence Agent (Deliveries, Outcomes, Secondary)"]
    A4 --> A5["5. Creative Intelligence Agent (Copy, PIL/OpenCV, Video Segments, VLM)"]
    A5 --> A6["6. A/B Comparison Agent (Poolability, Confounders, Proposals)"]
    A6 --> A7["7. Budget Optimization Agent (SciPy MILP)"]
    A7 --> A8["8. Campaign Planning Agent (Rationale & Evidence Ledger)"]
    A8 --> VAL["Deterministic Constraint & Evidence Validator"]
    VAL --> CSV["output.csv + traces/agent_traces.jsonl"]
    CSV --> EVAL["Independent Evaluator (evaluation.md + usage_report.md)"]
```

### Decision & Constraint Gate Sequence

```mermaid
sequenceDiagram
    autonumber
    participant Main as main.py
    participant Repo as DatasetRepository
    participant Cre as CreativeIntelligence
    participant AB as ABTestingEngine
    participant Opt as BudgetOptimizer (MILP)
    participant Eval as IndependentEvaluator

    Main->>Repo: Query scopes, ad_limits, deliveries, outcomes, secondaries (<= as_of)
    Repo-->>Main: Cutoff-safe records (signed over provisional)
    Main->>Cre: Inspect copy/language/CTA + PIL stats + OpenCV segment frames
    Cre-->>Main: Trafficking eligibility + creative recommendations
    Main->>AB: Analyze completed comparisons + price/schedule future tests
    AB-->>Main: Poolability-verified findings + test proposals
    Main->>Opt: Solve MILP over compliant candidates under all caps
    Opt-->>Main: Allocations + reconciled unallocated_budget_usd
    Main->>Eval: Audit 6 dimensions across 500 cases
    Eval-->>Main: evaluation/evaluation.md (500/500 PASS) + evaluation/usage_report.md
```

---

## ⚙️ Core Methodology

- **Temporal Cutoffs & Snapshot Precedence**: Every SQLite query filters `reported_on <= as_of` and `effective_on <= as_of`. Operational/provisional dashboard exports are excluded whenever signed outcome reports exist; `pending` (`null`) reports never count as passing or zero.
- **Multimodal Creative Inspection**: Inspects ad copy, script language (`en`, `te`, `mr/hi`, `zh`, `fr/es`), CTAs, multi-image carousels, `Pillow`/`NumPy` visual stats (dark/light fractions, brightness, RGB dominance), `.mp4` `mvhd` durations, `OpenCV` frames sampled from exact `video_segment_metrics` windows, and optional VLM reasoning.
- **A/B Testing & Poolability**: Pools multi-delivery arms only when `assignment_method` establishes disjoint, deduplicated subjects; flags confounders (`ab-test_52`, `219`, `541`, `596`) and multi-variable changes (`ab-test_32`); computes `estimated_cost_usd`, `fits_budget`, and `fits_deadline` for proposed tests.
- **MILP Optimization**: `scipy.optimize.milp` solves continuous spend variables and binary indivisible-block indicators (`x_i - price_i * y_j = 0`) while guaranteeing `sum(allocations_usd) + unallocated_budget_usd == budget_usd`.
- **Provider Abstraction & Token Tracking**: Supports `openai`, `gemini`, `anthropic`, `grok`, `groq`, `ollama`, and `deterministic` fallback (`models/provider.py`, `utils/token_tracker.py`). When no external API key is set, `usage_report.md` honestly reports `0` live model calls and `0` tokens.

---

## 🚀 Setup & Reproduction Commands

```bash
# 1. Install dependencies
pip install -r code/requirements.txt

# 2. Optional: configure a live LLM/VLM key
cp code/.env.example code/.env

# 3. Run the full 500-request pipeline + independent evaluator
python code/main.py

# 4. Run sample regression (37 worked samples)
python code/main.py --sample

# 5. Run the automated test suite (12 tests)
python -m pytest code/tests -v

# 6. Run the independent evaluator standalone
python code/evaluation/main.py
```

---

## 📚 Additional Documentation

- [`INTERVIEW_PREPARATION.md`](./INTERVIEW_PREPARATION.md) — 30 technical interview questions and honest engineering answers.
- [`evaluation/evaluation.md`](./evaluation/evaluation.md) — Per-case evaluation verdicts across all 500 scored requests (`500/500 PASS`).
- [`evaluation/usage_report.md`](./evaluation/usage_report.md) — Full-run token usage and cost report.

---

<div align="center">

**Crafted By 𝕊𝕦𝕟𝕚𝕝 𝕊𝕙𝕒𝕣𝕞𝕒**

[![GitHub](https://img.shields.io/badge/GitHub-%40sunbyte16-181717?style=flat-square&logo=github)](https://github.com/sunbyte16)
&nbsp;•&nbsp;
[![LinkedIn](https://img.shields.io/badge/LinkedIn-Sunil%20Kumar-0A66C2?style=flat-square&logo=linkedin)](https://www.linkedin.com/in/sunil-kumar-bb88bb31a/)
&nbsp;•&nbsp;
[![Portfolio](https://img.shields.io/badge/Portfolio-Live%20Site-00C7B7?style=flat-square&logo=netlify)](https://lively-dodol-cc397c.netlify.app)

</div>
