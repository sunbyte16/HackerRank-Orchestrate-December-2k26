# Contributing to HackerRank Orchestrate — December 2026 Solution

Thank you for your interest in contributing to this project! Follow these guidelines to keep the agent architecture, constraint guarantees, and test suite clean and reproducible.

## Getting Started

1. **Fork & Clone**
   ```bash
   git clone https://github.com/sunbyte16/hackerrank-orchestrate-december26.git
   cd hackerrank-orchestrate-december26
   ```

2. **Install Dependencies**
   ```bash
   pip install -r code/requirements.txt
   cp code/.env.example code/.env
   ```

3. **Run the Automated Test Suite**
   ```bash
   python -m pytest code/tests -v
   ```

## Development Rules

- **Preserve Challenge Integrity**: Never modify files inside `dataset/` or hardcode case-specific answers.
- **Respect Cutoff Semantics**: All SQLite and brief retrievals must enforce `reported_on <= as_of` and `effective_on <= as_of`.
- **Never Relax Hard Constraints**: Allocations must never exceed `budget_usd`, `scope.max_spend_usd`, `ad_limits.max_spend_usd`, or violate `secondary_limit_pct` (`meets_limit == True`).
- **Keep Secrets Out of Git**: Never commit `.env` files, API keys, or private tokens.
- **Test Before PR**: Ensure `python -m pytest code/tests -v` and `python code/main.py` pass `500/500` in `code/evaluation/evaluation.md` before submitting a pull request.

## Pull Request Process

1. Create a feature branch (`git checkout -b feat/your-improvement`).
2. Add unit and regression tests in `code/tests/`.
3. Update `code/README.md` or `README.md` if CLI flags, models, or schemas change.
4. Open a pull request describing the change, motivation, and test results.
