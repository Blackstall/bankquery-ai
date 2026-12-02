"""Tests run without any language model (a fake model is injected where needed) and never touch data/state."""

import os
import tempfile

os.environ["LLM_PROVIDER"] = "none"
os.environ["BANKQUERY_STATE_DIR"] = tempfile.mkdtemp(prefix="bq-state-")

import pytest

from bankquery import config, data_gen

if not config.DB_PATH.exists():
    data_gen.build()


@pytest.fixture
def fake_llm(monkeypatch):
    """Replace the model with a scripted one: each call returns the next SqlAnswer in the list."""
    from bankquery import llm, nl2sql

    calls: list[list] = []

    def install(*answers):
        queue = list(answers)

        def generate(model, messages):
            calls.append(list(messages))
            nxt = queue.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return llm.SqlAnswer(sql=nxt[0], explanation=nxt[1])

        monkeypatch.setattr(nl2sql.llm, "get_llm", lambda refresh=False: (object(), llm.LLMInfo("fake", "scripted", "test")))
        monkeypatch.setattr(nl2sql.llm, "generate", generate)
        return calls

    return install
