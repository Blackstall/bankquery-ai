"""LLM selection and the structured SQL-generation call.

LLM_PROVIDER=auto picks an OpenAI-compatible API when OPENAI_API_KEY is set, otherwise a local Ollama server when
it is reachable and has the model, otherwise none (the app then answers from the verified query library only).
Ollama is reached through its OpenAI-compatible endpoint, so one LangChain client covers both.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

import httpx
from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, Field

from . import config

log = logging.getLogger("bankquery.llm")


class SqlAnswer(BaseModel):
    """What the model must return."""

    sql: str | None = Field(description="One SQLite SELECT statement, or null if the question must not or cannot be answered")
    explanation: str = Field(description="One short sentence: what the query does, or why there is no query")


@dataclass
class LLMInfo:
    provider: str  # openai | ollama | none
    model: str
    reason: str

    @property
    def label(self) -> str:
        return "none (verified query library only)" if self.provider == "none" else f"{self.provider}:{self.model}"


_lock = threading.Lock()
_cached: tuple[BaseChatModel | None, LLMInfo] | None = None


def _ollama_ready() -> bool:
    try:
        r = httpx.get(f"{config.OLLAMA_BASE_URL}/api/tags", timeout=2)
        names = {m["name"] for m in r.json().get("models", [])}
        return config.OLLAMA_MODEL in names or f"{config.OLLAMA_MODEL}:latest" in names
    except Exception:
        return False


def _client(base_url: str | None, key: str, model: str, ollama: bool = False) -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    # The output cap matters: a 3B model can fall into a repetition loop ("outstanding_myr, outstanding_myr, ...")
    # and run until the timeout. langchain-openai sends max_tokens as max_completion_tokens, which Ollama's
    # OpenAI-compatible endpoint ignores, so for Ollama the cap goes in the request body as max_tokens.
    cap = {"extra_body": {"max_tokens": config.LLM_MAX_TOKENS}} if ollama else {"max_tokens": config.LLM_MAX_TOKENS}
    return ChatOpenAI(model=model, api_key=key, base_url=base_url, temperature=0, timeout=config.LLM_TIMEOUT_S, max_retries=0, **cap)


def get_llm(refresh: bool = False) -> tuple[BaseChatModel | None, LLMInfo]:
    global _cached
    with _lock:
        if _cached is not None and not refresh:
            return _cached
        choice = config.LLM_PROVIDER
        if choice in ("auto", "openai") and config.OPENAI_API_KEY:
            result = (_client(config.OPENAI_BASE_URL, config.OPENAI_API_KEY, config.OPENAI_MODEL),
                      LLMInfo("openai", config.OPENAI_MODEL, "OPENAI_API_KEY set"))
        elif choice in ("auto", "ollama") and _ollama_ready():
            result = (_client(f"{config.OLLAMA_BASE_URL}/v1", "ollama", config.OLLAMA_MODEL, ollama=True),
                      LLMInfo("ollama", config.OLLAMA_MODEL, "local Ollama reachable"))
        else:
            reason = "LLM_PROVIDER=none" if choice == "none" else "no OPENAI_API_KEY and no reachable Ollama model"
            if choice in ("openai", "ollama"):
                log.warning("LLM_PROVIDER=%s is not available", choice)
            result = (None, LLMInfo("none", "", reason))
        _cached = result
        return result


def generate(model: BaseChatModel, messages: list[tuple[str, str]]) -> SqlAnswer:
    """One schema-constrained call (json_schema: the only mode that was reliable on small local models)."""
    structured = model.with_structured_output(SqlAnswer, method="json_schema")
    out = structured.invoke(messages)
    if isinstance(out, dict):
        out = SqlAnswer(**out)
    return out
