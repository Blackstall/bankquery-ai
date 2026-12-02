"""Settings, all overridable with environment variables."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DB_PATH = Path(os.environ.get("BANKQUERY_DB", ROOT / "data" / "bank.db"))
STATE_DIR = Path(os.environ.get("BANKQUERY_STATE_DIR", ROOT / "data" / "state"))

# The synthetic bank's "today". Relative questions ("this month", "last quarter") are answered against it, so
# results do not change with the real calendar.
AS_OF = date(2026, 11, 30)
DATA_START = date(2025, 1, 1)
SEED = 2026

# Query limits
MAX_ROWS = int(os.environ.get("BANKQUERY_MAX_ROWS", "1000"))
QUERY_TIMEOUT_S = float(os.environ.get("BANKQUERY_QUERY_TIMEOUT_S", "5"))
MAX_QUESTION_CHARS = 500

# LLM
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "auto")  # auto | openai | ollama | none
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL") or None
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")
LLM_TIMEOUT_S = float(os.environ.get("LLM_TIMEOUT_S", "60"))
LLM_MAX_TOKENS = int(os.environ.get("LLM_MAX_TOKENS", "600"))
FEW_SHOT_K = int(os.environ.get("BANKQUERY_FEW_SHOT_K", "3"))

RATE_LIMIT_PER_MIN = int(os.environ.get("BANKQUERY_RATE_LIMIT", "30"))
