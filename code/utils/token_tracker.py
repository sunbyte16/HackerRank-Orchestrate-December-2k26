"""Token usage and cost accounting across model providers."""

from __future__ import annotations

import threading
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List


# Published per-1M-token USD pricing for common models (input, output).
# Unknown/local models default to (0.0, 0.0) and are labeled clearly.
MODEL_PRICING_PER_1M: Dict[str, tuple[float, float]] = {
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
    "o3-mini": (1.10, 4.40),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "claude-3-5-sonnet-latest": (3.00, 15.00),
    "claude-3-7-sonnet-latest": (3.00, 15.00),
    "claude-3-5-haiku-latest": (0.80, 4.00),
    "grok-2-latest": (2.00, 10.00),
    "grok-2-vision-1212": (2.00, 10.00),
    "llama-3.3-70b-versatile": (0.59, 0.79),
}


@dataclass
class ModelUsageStats:
    """Accumulated usage for a single (provider, model) pair."""

    provider: str
    model: str
    calls: int = 0
    cache_hits: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    failures: int = 0
    roles: Dict[str, int] = field(default_factory=lambda: defaultdict(int))


class TokenTracker:
    """Thread-safe tracker for actual LLM/VLM calls, tokens, and estimated cost."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stats: Dict[tuple[str, str], ModelUsageStats] = {}
        self.total_requests_processed: int = 0

    def record_call(
        self,
        provider: str,
        model: str,
        role: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cached: bool = False,
        failed: bool = False,
    ) -> None:
        """Record an actual model invocation or cache hit."""
        key = (provider, model)
        in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, (0.0, 0.0))
        cost = ((input_tokens * in_rate) + (output_tokens * out_rate)) / 1_000_000.0
        with self._lock:
            if key not in self._stats:
                self._stats[key] = ModelUsageStats(provider=provider, model=model)
            st = self._stats[key]
            if cached:
                st.cache_hits += 1
            elif failed:
                st.failures += 1
            else:
                st.calls += 1
                st.input_tokens += int(input_tokens)
                st.output_tokens += int(output_tokens)
                st.estimated_cost_usd += cost
            st.roles[role] += 1

    def set_requests_processed(self, count: int) -> None:
        """Set total request count for per-request averages."""
        with self._lock:
            self.total_requests_processed = count

    def summary(self) -> Dict[str, Any]:
        """Return overall and per-model breakdown."""
        with self._lock:
            breakdown: List[Dict[str, Any]] = []
            tot_calls = 0
            tot_cache = 0
            tot_in = 0
            tot_out = 0
            tot_cost = 0.0
            tot_fail = 0
            for st in self._stats.values():
                tot_calls += st.calls
                tot_cache += st.cache_hits
                tot_in += st.input_tokens
                tot_out += st.output_tokens
                tot_cost += st.estimated_cost_usd
                tot_fail += st.failures
                breakdown.append(
                    {
                        "provider": st.provider,
                        "model": st.model,
                        "calls": st.calls,
                        "cache_hits": st.cache_hits,
                        "failures": st.failures,
                        "input_tokens": st.input_tokens,
                        "output_tokens": st.output_tokens,
                        "total_tokens": st.input_tokens + st.output_tokens,
                        "estimated_cost_usd": round(st.estimated_cost_usd, 6),
                        "roles": dict(st.roles),
                    }
                )
            n = max(1, self.total_requests_processed)
            tot_tokens = tot_in + tot_out
            return {
                "requests_in_run": self.total_requests_processed,
                "total_calls": tot_calls,
                "total_cache_hits": tot_cache,
                "total_failures": tot_fail,
                "total_input_tokens": tot_in,
                "total_output_tokens": tot_out,
                "total_tokens": tot_tokens,
                "avg_tokens_per_request": round(tot_tokens / n, 2) if self.total_requests_processed else 0.0,
                "estimated_total_cost_usd": round(tot_cost, 6),
                "estimated_cost_per_request_usd": round(tot_cost / n, 6) if self.total_requests_processed else 0.0,
                "per_model": breakdown,
            }
