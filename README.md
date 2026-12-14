<div align="center">

# 🎯 Autonomous Marketing Budget Optimization Agent
### HackerRank Orchestrate — December 2026: *"Are the Campaigns Working?"*

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![SciPy MILP](https://img.shields.io/badge/Optimization-SciPy%20MILP-8CAAE6?style=for-the-badge&logo=scipy&logoColor=white)](https://scipy.org/)
[![OpenCV](https://img.shields.io/badge/Multimodal-OpenCV%20%2B%20Pillow-5C3EE8?style=for-the-badge&logo=opencv&logoColor=white)](https://opencv.org/)
[![Pydantic](https://img.shields.io/badge/Schemas-Pydantic%20v2-E92063?style=for-the-badge&logo=pydantic&logoColor=white)](https://docs.pydantic.dev/)
[![Pytest](https://img.shields.io/badge/Tests-12%2F12%20Passed-2ea043?style=for-the-badge&logo=pytest&logoColor=white)](./code/tests)
[![Evaluation](https://img.shields.io/badge/Evaluator-500%2F500%20PASS-2ea043?style=for-the-badge&logo=checkmarx&logoColor=white)](./code/evaluation/evaluation.md)
[![Samples](https://img.shields.io/badge/Worked%20Samples-37%2F37%20Exact-58a6ff?style=for-the-badge)](./dataset/sample_output.csv)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](./LICENSE)

<br/>

**Crafted By 𝕊𝕦𝕟𝕚𝕝 𝕊𝕙𝕒𝕣𝕞𝕒**

[![GitHub](https://img.shields.io/badge/GitHub-%40sunbyte16-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/sunbyte16)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-Sunil%20Kumar-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/sunil-kumar-bb88bb31a/)
[![Portfolio](https://img.shields.io/badge/Portfolio-Live%20Site-00C7B7?style=for-the-badge&logo=netlify&logoColor=white)](https://lively-dodol-cc397c.netlify.app)

</div>

---

## 📌 Overview

An **evidence-driven, multimodal, tool-using autonomous marketing budget optimization agent** built for the **HackerRank Orchestrate — December 2026** challenge ([`problem_statement.md`](./problem_statement.md)).

Across **500 scored marketing requests** and **30 client campaigns**, the system autonomously:
- 🔍 **Retrieves & Joins Relational Evidence** across 8 SQLite databases and 30 markdown campaign briefs while strictly enforcing decision cutoffs (`reported_on <= as_of`, `effective_on <= as_of`).
- 🛡️ **Protects Secondary Metrics & Eligibility** (`<=`, `>=`) without treating `pending` (`null`) reports as passing or zero, and rejects operational/provisional exports when signed outcome reports exist.
- 🎨 **Inspects Multimodal Creative Assets** (ad copy, language scripts, CTAs, image/carousel visual statistics via `Pillow` + `NumPy`, `.mp4` duration, `OpenCV` segment-window keyframes, `video_segment_metrics`, and optional VLM analysis).
- 🧪 **Analyzes & Designs A/B Comparisons**, guarding against confounded multi-variable edits and unlinked refill deliveries while pricing and scheduling future experiments (`estimated_cost_usd`, `fits_budget`, `fits_deadline`).
- ⚖️ **Optimizes Budgets via Mixed-Integer Linear Programming (`scipy.optimize.milp`)** across continuous spend caps, binary indivisible full-block bookings, and mutually exclusive full-budget reservations with exact reconciliation (`allocated + unallocated = budget_usd`).
- ✅ **Independently Audits Every Decision** across 6 deterministic/semantic dimensions (`500/500 PASS` in [`code/evaluation/evaluation.md`](./code/evaluation/evaluation.md)).

---

## 🖼️ Visual Showcase & Screenshots

### 1. System Architecture
![Multi-Agent Architecture](./images/architecture_overview.png)

### 2. 500-Request Run Analytics & Evaluation Summary
> Computed directly from the 500 generated plans in `output.csv`: **\$63,384** allocated (`90.4%`) across eligible, constraint-compliant placements, **\$6,752** safely held unallocated, **96** analyzed A/B comparisons, **58** cases with trafficking exclusions enforced, and **500/500 PASS**.

![Budget Optimization Analytics](./images/budget_analytics.png)

### 3. Multimodal Creative Asset Inspection
![Multimodal Creative Pipeline](./images/multimodal_creative_pipeline.png)

### 4. End-to-End Execution, Testing & Evaluation Output
![Test and Evaluation Run](./images/test_and_eval_run.png)

---

## 🏗️ Modern Architecture Diagrams

### 1. Multi-Agent Pipeline Architecture

```mermaid
flowchart TD
    REQ["📄 Marketing Request CSV<br/>(case_id, as_of, budget, metrics)"] --> A1["🧠 1. Request Understanding Agent<br/>Objectives, cutoffs, test prices & deadlines"]
    A1 --> A2["📘 2. Campaign Intelligence Agent<br/>30 Client Briefs (.md) & qualifying rules"]
    A2 --> A3["🛡️ 3. Scope & Eligibility Agent<br/>case_scopes.sqlite & ad_limits.sqlite"]
    A3 --> A4["📊 4. Performance Intelligence Agent<br/>Deliveries, signed outcomes & secondary metrics"]
    A4 --> A5["🎨 5. Creative Intelligence Agent<br/>Copy/Lang/CTA + PIL/NumPy + OpenCV .mp4 + VLM"]
    A5 --> A6["🧪 6. A/B Comparison Agent<br/>Poolability guard, confounders & test proposals"]
    A6 --> A7["⚖️ 7. Budget Optimization Agent<br/>SciPy MILP (Caps + Indivisible Blocks)"]
    A7 --> A8["📝 8. Campaign Planning Agent<br/>EvidenceLedger + Rationale Synthesis"]
    A8 --> VAL["🔒 Deterministic Validators<br/>Budget, Constraints & Cutoff Citations"]
    VAL --> OUT["📦 output.csv (500 rows) + Traces"]
    OUT --> EVAL["🔍 Independent 6-Axis Evaluator<br/>evaluation.md + usage_report.md"]
```

### 2. Request-to-Decision Execution Sequence

```mermaid
sequenceDiagram
    autonumber
    participant CLI as code/main.py
    participant DB as DatasetRepository (SQLite RO)
    participant CV as CreativeTools (PIL/OpenCV/VLM)
    participant AB as ABTestingEngine
    participant MILP as BudgetOptimizer (SciPy MILP)
    participant EV as IndependentEvaluator

    CLI->>DB: Load brief, case_scopes, ad_limits (<= as_of)
    DB-->>CLI: Eligible scopes & active trafficking/spend limits
    CLI->>DB: Fetch deliveries, outcome_reports, secondary_reports (<= as_of)
    DB-->>CLI: Signed vs provisional snapshots & pending flags
    CLI->>CV: Inspect copy, language, CTA, images & video segment frames
    CV-->>CLI: Trafficking eligibility + creative recommendations
    CLI->>AB: Analyze ab_tests (poolability & confounders) + price future tests
    AB-->>CLI: Analyzed comparisons + proposed test feasibility
    CLI->>MILP: Optimize allocations under caps, limits & secondary constraints
    MILP-->>CLI: Optimal allocations + exact unallocated_budget_usd
    CLI->>EV: Audit evidence, metric math, creative, AB, constraints & CSV
    EV-->>CLI: 500/500 PASS -> evaluation.md & usage_report.md
```

### 3. Relational Dataset & Temporal Cutoff Schema

```mermaid
erDiagram
    MARKETING_REQUESTS ||--o{ CASE_SCOPES : "case_id"
    MARKETING_REQUESTS }o--|| CAMPAIGN_BRIEFS : "campaign_id"
    CASE_SCOPES ||--o{ DELIVERY_REPORT : "scope_id"
    ADS ||--o{ DELIVERY_REPORT : "ad_id"
    CASE_SCOPES ||--o{ AD_LIMITS : "scope_id + ad_id (effective_on <= as_of)"
    DELIVERY_REPORT ||--o{ OUTCOME_REPORTS : "delivery_id (reported_on <= as_of)"
    DELIVERY_REPORT ||--o{ SECONDARY_REPORTS : "delivery_id (reported_on <= as_of)"
    DELIVERY_REPORT ||--o{ VIDEO_SEGMENT_METRICS : "delivery_id (segment bounds)"
    DELIVERY_REPORT ||--o{ AB_TESTS : "delivery_id (arm_01 vs arm_02)"
```

### 4. Constrained Budget Decision Logic

```mermaid
flowchart LR
    CAND["Candidate (ad_id, scope_id)"] --> C1{"Scope eligible == 1<br/>& cap > 0?"}
    C1 -- No --> REJ["❌ Reject & Log Reason"]
    C1 -- Yes --> C2{"Passes Trafficking<br/>(Copy/CTA/Visual/Segment)?"}
    C2 -- No --> REJ
    C2 -- Yes --> C3{"Outcome Confirmed<br/>& >= Min Threshold?"}
    C3 -- No --> REJ
    C3 -- Yes --> C4{"Secondary Confirmed<br/>& meets_limit == True?"}
    C4 -- No --> REJ
    C4 -- Yes --> OPT["✅ Enter SciPy MILP Pool<br/>Continuous Caps + Binary Blocks"]
    OPT --> INV["💰 sum(alloc) + unalloc == budget_usd"]
```

---

## ✨ Key Technical Capabilities

| Module | Purpose | Highlights |
| --- | --- | --- |
| **Data Retrieval** | [`code/tools/database_tools.py`](./code/tools/database_tools.py) | Read-only SQLite URI connections (`?mode=ro`), brief/catalog caching, `reported_on <= as_of` & `effective_on <= as_of` enforcement |
| **Metric Engine** | [`code/intelligence/metric_engine.py`](./code/intelligence/metric_engine.py) | Excludes provisional/operational exports when signed reports exist; handles `cost_per_outcome`, `max_confirmed_outcomes`, `net_value`, & `pending`/`unavailable` `null` semantics |
| **Multimodal Creative** | [`code/tools/creative_tools.py`](./code/tools/creative_tools.py) | `Pillow`/`NumPy` image & carousel analysis, pure-Python `.mp4` `mvhd` duration, `OpenCV` segment-window frame extraction, script/language detection, & VLM support |
| **A/B Intelligence** | [`code/intelligence/ab_testing.py`](./code/intelligence/ab_testing.py) | Detects multi-delivery arm poolability vs unlinked refill confounders; guards against false single-element attribution; computes proposed test costs & deadlines |
| **MILP Optimizer** | [`code/intelligence/budget_optimizer.py`](./code/intelligence/budget_optimizer.py) | `scipy.optimize.milp` handling shared scope caps, per-ad caps, binary indivisible full-block bookings, and mutually exclusive full-budget reservations |
| **Model Provider** | [`code/models/provider.py`](./code/models/provider.py) | Unified interface for OpenAI, Google Gemini, Anthropic, Grok, Groq, Ollama, and zero-API-key `deterministic` fallback with disk caching & token tracking |
| **Independent Evaluator** | [`code/evaluation/evaluator.py`](./code/evaluation/evaluator.py) | 6-dimension verifier emitting per-case verdicts (`evaluation.md`), CSV/JSON contract validation, and token/cost accounting (`usage_report.md`) |

---

## 📂 Repository Structure

```text
hackerrank-orchestrate-december26/
├── 📄 README.md                       # Project documentation (this file)
├── 📄 LICENSE                         # MIT License
├── 📄 CONTRIBUTING.md                 # Contribution guide & engineering rules
├── 📄 CODE_OF_CONDUCT.md              # Community Code of Conduct
├── 📄 .gitignore                      # Excludes .env, caches, & generated submission archives
├── 📁 .github/                        # Issue & Pull Request templates
├── 📁 images/                         # Architecture, analytics, creative & test screenshots
├── 📁 dataset/                        # Original challenge dataset (preserved intact)
├── 📁 code/
│   ├── 📄 main.py                     # Pipeline CLI & concurrent orchestrator
│   ├── 📄 config.py                   # Path, concurrency & model configuration
│   ├── 📄 requirements.txt            # Python dependencies
│   ├── 📄 .env.example                # Multi-provider environment template
│   ├── 📄 README.md                   # Solution-specific documentation
│   ├── 📄 INTERVIEW_PREPARATION.md    # 30 technical Q&A pairs on design & trade-offs
│   ├── 📁 agents/                     # 8 modular agents (Request -> Planning)
│   ├── 📁 tools/                      # SQLite, CSV, creative, performance, A/B & validation tools
│   ├── 📁 intelligence/               # Metric, creative, A/B, evidence & MILP engines
│   ├── 📁 models/                     # Pydantic schemas, system prompts & LLM/VLM provider
│   ├── 📁 evaluation/                 # Independent 6-axis evaluator + evaluation.md + usage_report.md
│   ├── 📁 tests/                      # 6 pytest modules (12 tests + 37 worked sample regressions)
│   └── 📁 utils/                      # DiskCache, TokenTracker, JSON & logging utilities
├── 📄 problem_statement.md            # Official challenge specification
├── 📄 AGENTS.md                       # Challenge agent & transcript guidelines
└── 📄 SUBMISSION.md                   # Official submission packaging instructions
```

---

## 🚀 Quick Start & Usage

### 1. Clone & Install

```bash
git clone https://github.com/sunbyte16/hackerrank-orchestrate-december26.git
cd hackerrank-orchestrate-december26
pip install -r code/requirements.txt
```

### 2. Configure Model Provider (Optional)

By default, the system runs cleanly in `deterministic` fallback mode without requiring any paid API key. To enable live LLM/VLM reasoning and visual frame inspection:

```bash
cp code/.env.example code/.env
# Add one key in code/.env: GEMINI_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY, XAI_API_KEY, or GROQ_API_KEY
```

### 3. Execute the Full 500-Request Pipeline

```bash
python code/main.py
```

### 4. Run Sample Regression & Automated Tests

```bash
# Run on the 37 worked sample requests
python code/main.py --sample

# Run the full pytest unit & regression suite (12 tests)
python -m pytest code/tests -v

# Run the standalone independent evaluator against output.csv
python code/evaluation/main.py
```

---

## 📊 Verified Results

| Verification Check | Outcome | Details |
| --- | --- | --- |
| **Worked Sample Regression** | ✅ **37 / 37 Exact** | Exact match on allocations, unallocated budget, decision metrics, & comparison flags |
| **Automated Test Suite** | ✅ **12 / 12 Passed** | Covers data loading, temporal cutoffs, provisional filtering, MILP, A/B poolability, & evidence |
| **Full Scored Run** | ✅ **500 / 500 PASS** | Every case verified in [`code/evaluation/evaluation.md`](./code/evaluation/evaluation.md); CSV schema valid |
| **Clean Extraction Check** | ✅ **Byte-for-Byte Match** | Extracting `code.zip` to a clean folder reproduces `output.csv` identically |

---

## 🤝 Contributing & License

Contributions, bug reports, and improvements are welcome! Please read [`CONTRIBUTING.md`](./CONTRIBUTING.md) and [`CODE_OF_CONDUCT.md`](./CODE_OF_CONDUCT.md) before opening a Pull Request.

Distributed under the **MIT License** — see [`LICENSE`](./LICENSE) for details.

---

<div align="center">

### **Crafted By 𝕊𝕦𝕟𝕚𝕝 𝕊𝕙𝕒𝕣𝕞𝕒**

[![GitHub](https://img.shields.io/badge/GitHub-sunbyte16-181717?style=flat-square&logo=github)](https://github.com/sunbyte16)
&nbsp;•&nbsp;
[![LinkedIn](https://img.shields.io/badge/LinkedIn-sunil--kumar-0A66C2?style=flat-square&logo=linkedin)](https://www.linkedin.com/in/sunil-kumar-bb88bb31a/)
&nbsp;•&nbsp;
[![Portfolio](https://img.shields.io/badge/Portfolio-netlify.app-00C7B7?style=flat-square&logo=netlify)](https://lively-dodol-cc397c.netlify.app)

</div>
