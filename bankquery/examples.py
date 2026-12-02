"""Few-shot example library: the development questions with their checked SQL.

The k most similar examples (BM25 over the question text) are put in the prompt. Only the dev set is used; the
held-out test set never enters the prompt. When the dev set itself is evaluated, the question being asked is
excluded (leave-one-out), so no example ever contains its own answer.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache

from . import config

EXAMPLES_PATH = config.ROOT / "eval" / "questions" / "dev.jsonl"

_TOKEN = re.compile(r"[a-z0-9]+")
STOP = {"a", "an", "the", "of", "in", "on", "for", "to", "by", "and", "or", "is", "are", "was", "were", "what", "which",
        "how", "show", "me", "our", "we", "each", "per", "with", "there", "did", "do", "does", "this", "that", "list", "give"}


def tokenize(text: str) -> list[str]:
    out = []
    for t in _TOKEN.findall(text.lower()):
        if t in STOP:
            continue
        for suf in ("ing", "ies", "es", "s"):
            if len(t) > 4 and t.endswith(suf):
                t = t[: -len(suf)] + ("y" if suf == "ies" else "")
                break
        out.append(t)
    return out


@dataclass(frozen=True)
class Example:
    id: str
    question: str
    sql: str


class Library:
    def __init__(self, items: list[Example], k1: float = 1.4, b: float = 0.75):
        self.items, self.k1, self.b = items, k1, b
        self.docs = [tokenize(e.question) for e in items]
        self.avgdl = sum(map(len, self.docs)) / max(len(self.docs), 1)
        df: dict[str, int] = {}
        for d in self.docs:
            for t in set(d):
                df[t] = df.get(t, 0) + 1
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def _score(self, q: list[str], i: int) -> float:
        d, s = self.docs[i], 0.0
        for t in set(q):
            if t in self.idf:
                f = d.count(t)
                s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(d) / self.avgdl))
        return s

    def search(self, question: str, k: int = config.FEW_SHOT_K, exclude: frozenset[str] = frozenset()) -> list[Example]:
        q = tokenize(question)
        scored = sorted(((self._score(q, i), -i) for i in range(len(self.items)) if self.items[i].id not in exclude), reverse=True)
        return [self.items[-i] for s, i in scored[:k] if s > 0]


@lru_cache(maxsize=1)
def library() -> Library:
    items = []
    if EXAMPLES_PATH.exists():
        for line in EXAMPLES_PATH.read_text(encoding="utf-8").splitlines():
            it = json.loads(line)
            if it.get("sql"):
                items.append(Example(it["id"], it["question"], it["sql"]))
    return Library(items)
