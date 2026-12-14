"""Configuration management for the Marketing Budget Optimization Agent."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

# Resolve repository paths relative to code/config.py
CODE_DIR = Path(__file__).resolve().parent
REPO_ROOT = CODE_DIR.parent
DATASET_DIR = Path(os.getenv("DATASET_DIR", str(REPO_ROOT / "dataset")))

# Load code/.env if present (never overwrite already-exported environment variables)
_ENV_FILE = CODE_DIR / ".env"
if _ENV_FILE.exists():
    load_dotenv(_ENV_FILE, override=False)
_ROOT_ENV = REPO_ROOT / ".env"
if _ROOT_ENV.exists():
    load_dotenv(_ROOT_ENV, override=False)


@dataclass(frozen=True)
class ModelConfig:
    """Configuration for LLM/VLM providers and models."""

    provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "auto"))
    reasoning_model: str = field(default_factory=lambda: os.getenv("REASONING_MODEL", ""))
    vision_model: str = field(default_factory=lambda: os.getenv("VISION_MODEL", ""))
    evaluator_model: str = field(default_factory=lambda: os.getenv("EVALUATOR_MODEL", ""))
    temperature: float = field(default_factory=lambda: float(os.getenv("LLM_TEMPERATURE", "0.0")))
    timeout_seconds: float = field(default_factory=lambda: float(os.getenv("LLM_TIMEOUT_SECONDS", "60.0")))
    max_retries: int = field(default_factory=lambda: int(os.getenv("LLM_MAX_RETRIES", "3")))
    max_concurrency: int = field(default_factory=lambda: int(os.getenv("MAX_CONCURRENCY", "4")))
    enable_llm: bool = field(default_factory=lambda: os.getenv("ENABLE_LLM", "true").lower() == "true")
    enable_cache: bool = field(default_factory=lambda: os.getenv("ENABLE_CACHE", "true").lower() == "true")


@dataclass(frozen=True)
class AppConfig:
    """Top-level application configuration."""

    repo_root: Path = REPO_ROOT
    code_dir: Path = CODE_DIR
    dataset_dir: Path = DATASET_DIR
    output_csv_path: Path = field(default_factory=lambda: Path(os.getenv("OUTPUT_CSV_PATH", str(REPO_ROOT / "output.csv"))))
    cache_dir: Path = field(default_factory=lambda: Path(os.getenv("CACHE_DIR", str(CODE_DIR / ".cache"))))
    trace_dir: Path = field(default_factory=lambda: Path(os.getenv("TRACE_DIR", str(CODE_DIR / "traces"))))
    eval_dir: Path = field(default_factory=lambda: CODE_DIR / "evaluation")
    checkpoint_path: Path = field(default_factory=lambda: Path(os.getenv("CHECKPOINT_PATH", str(CODE_DIR / ".cache" / "checkpoint.jsonl"))))
    budget_tolerance_usd: float = 1e-6
    models: ModelConfig = field(default_factory=ModelConfig)


def get_config() -> AppConfig:
    """Return a fresh AppConfig instance."""
    return AppConfig()
