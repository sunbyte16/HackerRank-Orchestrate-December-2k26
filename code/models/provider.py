"""Multi-provider LLM & VLM abstraction with retries, caching, rate-limit handling, and token tracking."""

from __future__ import annotations

import base64
import mimetypes
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from config import ModelConfig
from utils.cache import DiskCache
from utils.json_utils import extract_json_object
from utils.token_tracker import TokenTracker


@dataclass
class ProviderResponse:
    text: str
    parsed_json: Optional[Any]
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cached: bool = False


class ModelProvider:
    """Unified provider client supporting OpenAI, Gemini, Anthropic, Grok, Groq, Ollama, and deterministic fallback."""

    def __init__(
        self,
        config: ModelConfig,
        tracker: TokenTracker,
        cache: DiskCache,
    ) -> None:
        self.config = config
        self.tracker = tracker
        self.cache = cache
        self.active_provider, self.default_reasoning_model, self.default_vision_model = self._detect_provider()

    def _detect_provider(self) -> tuple[str, str, str]:
        pref = (self.config.provider or "auto").lower()
        if not self.config.enable_llm or pref == "deterministic":
            return "deterministic", "deterministic-fallback", "deterministic-fallback"

        def _has(name: str) -> bool:
            return bool(os.getenv(name, "").strip())

        if pref in ("openai", "auto") and _has("OPENAI_API_KEY"):
            return (
                "openai",
                self.config.reasoning_model or "gpt-4o-mini",
                self.config.vision_model or "gpt-4o-mini",
            )
        if pref in ("gemini", "google", "auto") and (_has("GEMINI_API_KEY") or _has("GOOGLE_API_KEY")):
            return (
                "gemini",
                self.config.reasoning_model or "gemini-2.5-flash",
                self.config.vision_model or "gemini-2.5-flash",
            )
        if pref in ("anthropic", "claude", "auto") and _has("ANTHROPIC_API_KEY"):
            return (
                "anthropic",
                self.config.reasoning_model or "claude-3-5-sonnet-latest",
                self.config.vision_model or "claude-3-5-sonnet-latest",
            )
        if pref in ("grok", "xai", "auto") and _has("XAI_API_KEY"):
            return (
                "grok",
                self.config.reasoning_model or "grok-2-latest",
                self.config.vision_model or "grok-2-vision-1212",
            )
        if pref in ("groq", "auto") and _has("GROQ_API_KEY"):
            return (
                "groq",
                self.config.reasoning_model or "llama-3.3-70b-versatile",
                self.config.vision_model or "llama-3.2-11b-vision-preview",
            )
        if pref == "ollama":
            return (
                "ollama",
                self.config.reasoning_model or "qwen2.5:14b",
                self.config.vision_model or "qwen2.5vl:7b",
            )
        if pref == "auto":
            # Probe local Ollama silently with a very short timeout
            ollama_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1").rstrip("/")
            try:
                resp = httpx.get(f"{ollama_url}/models", timeout=0.6)
                if resp.status_code == 200:
                    data = resp.json().get("data", [])
                    first_id = data[0]["id"] if data else "llama3.1"
                    return (
                        "ollama",
                        self.config.reasoning_model or first_id,
                        self.config.vision_model or first_id,
                    )
            except Exception:
                pass
        return "deterministic", "deterministic-fallback", "deterministic-fallback"

    @property
    def is_llm_available(self) -> bool:
        return self.active_provider != "deterministic"

    def _model_for_role(self, role: str, has_images: bool) -> str:
        if role == "evaluator" and self.config.evaluator_model:
            return self.config.evaluator_model
        if has_images:
            return self.default_vision_model
        return self.default_reasoning_model

    def generate(
        self,
        role: str,
        system_prompt: str,
        user_prompt: str,
        image_paths: Optional[List[Path]] = None,
        expect_json: bool = True,
    ) -> Optional[ProviderResponse]:
        """Execute a model call with caching, retries, and token accounting.

        Returns None when operating in deterministic fallback mode or if all retries fail.
        """
        if not self.is_llm_available:
            return None

        imgs = [Path(p) for p in (image_paths or []) if Path(p).exists()]
        model = self._model_for_role(role, has_images=bool(imgs))
        cache_key = {
            "provider": self.active_provider,
            "model": model,
            "role": role,
            "system": system_prompt,
            "user": user_prompt,
            "images": [str(p) for p in imgs],
            "expect_json": expect_json,
        }
        cached = self.cache.get("llm", cache_key)
        if cached is not None:
            self.tracker.record_call(
                provider=self.active_provider,
                model=model,
                role=role,
                input_tokens=0,
                output_tokens=0,
                cached=True,
            )
            return ProviderResponse(
                text=cached["text"],
                parsed_json=cached.get("parsed_json"),
                provider=self.active_provider,
                model=model,
                input_tokens=0,
                output_tokens=0,
                cached=True,
            )

        last_err: Optional[Exception] = None
        for attempt in range(max(1, self.config.max_retries)):
            try:
                text, in_tok, out_tok = self._dispatch(model, system_prompt, user_prompt, imgs, expect_json)
                parsed = extract_json_object(text) if expect_json else None
                self.tracker.record_call(
                    provider=self.active_provider,
                    model=model,
                    role=role,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cached=False,
                )
                self.cache.set("llm", cache_key, {"text": text, "parsed_json": parsed})
                return ProviderResponse(
                    text=text,
                    parsed_json=parsed,
                    provider=self.active_provider,
                    model=model,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cached=False,
                )
            except Exception as exc:
                last_err = exc
                backoff = min(8.0, 1.0 * (2 ** attempt))
                time.sleep(backoff)

        self.tracker.record_call(
            provider=self.active_provider,
            model=model,
            role=role,
            failed=True,
        )
        return None

    def _encode_image(self, path: Path) -> tuple[str, str]:
        mime, _ = mimetypes.guess_type(str(path))
        mime = mime or "image/jpeg"
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        return mime, b64

    def _dispatch(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        image_paths: List[Path],
        expect_json: bool,
    ) -> tuple[str, int, int]:
        timeout = self.config.timeout_seconds
        temp = self.config.temperature

        if self.active_provider in ("openai", "grok", "groq", "ollama"):
            from openai import OpenAI

            base_url = None
            if self.active_provider == "openai":
                api_key = os.getenv("OPENAI_API_KEY", "")
            elif self.active_provider == "grok":
                api_key = os.getenv("XAI_API_KEY", "")
                base_url = "https://api.x.ai/v1"
            elif self.active_provider == "groq":
                api_key = os.getenv("GROQ_API_KEY", "")
                base_url = "https://api.groq.com/openai/v1"
            else:
                api_key = "ollama"
                base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")

            client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout)
            content: List[Dict[str, Any]] = [{"type": "text", "text": user_prompt}]
            for p in image_paths:
                mime, b64 = self._encode_image(p)
                content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})

            kwargs: Dict[str, Any] = {
                "model": model,
                "temperature": temp,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": content if image_paths else user_prompt},
                ],
            }
            if expect_json and self.active_provider in ("openai", "groq"):
                kwargs["response_format"] = {"type": "json_object"}

            resp = client.chat.completions.create(**kwargs)
            txt = resp.choices[0].message.content or ""
            in_tok = int(getattr(resp.usage, "prompt_tokens", 0) or 0)
            out_tok = int(getattr(resp.usage, "completion_tokens", 0) or 0)
            return txt, in_tok, out_tok

        if self.active_provider == "gemini":
            api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            parts: List[Dict[str, Any]] = [{"text": user_prompt}]
            for p in image_paths:
                mime, b64 = self._encode_image(p)
                parts.append({"inline_data": {"mime_type": mime, "data": b64}})
            payload: Dict[str, Any] = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"temperature": temp},
            }
            if expect_json:
                payload["generationConfig"]["responseMimeType"] = "application/json"
            r = httpx.post(url, json=payload, timeout=timeout)
            r.raise_for_status()
            data = r.json()
            txt = data["candidates"][0]["content"]["parts"][0]["text"]
            meta = data.get("usageMetadata", {})
            return txt, int(meta.get("promptTokenCount", 0)), int(meta.get("candidatesTokenCount", 0))

        if self.active_provider == "anthropic":
            api_key = os.getenv("ANTHROPIC_API_KEY", "")
            url = "https://api.anthropic.com/v1/messages"
            content_blocks: List[Dict[str, Any]] = []
            for p in image_paths:
                mime, b64 = self._encode_image(p)
                content_blocks.append(
                    {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}}
                )
            content_blocks.append({"type": "text", "text": user_prompt})
            r = httpx.post(
                url,
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": model,
                    "max_tokens": 2048,
                    "temperature": temp,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": content_blocks}],
                },
                timeout=timeout,
            )
            r.raise_for_status()
            data = r.json()
            txt = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
            usage = data.get("usage", {})
            return txt, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))

        raise RuntimeError(f"Unsupported provider: {self.active_provider}")
