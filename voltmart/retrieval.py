"""BM25 (Okapi) retrieval over the FAQ knowledge base.

Each FAQ is indexed as a weighted bag of words: question x3, keywords x3,
sub-category x1, answer x1 (field weighting by term repetition, a cheap BM25F).
Queries get synonym expansion (textproc.query_tokens). Scores are raw BM25;
`coverage` (share of distinct query terms that matched) is returned as well so
callers can apply a threshold that does not depend on query length alone.
"""
from __future__ import annotations

import difflib
import math
from collections import Counter
from dataclasses import dataclass, field

from . import textproc


@dataclass
class Hit:
    id: str
    score: float
    coverage: float
    matched: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"id": self.id, "score": round(self.score, 3), "coverage": round(self.coverage, 3), "matched": self.matched}


class BM25Index:
    def __init__(self, docs: list[tuple[str, list[str]]], k1: float = 1.4, b: float = 0.6):
        """docs: list of (doc_id, tokens)."""
        self.k1, self.b = k1, b
        self.ids = [d for d, _ in docs]
        self.tf = [Counter(toks) for _, toks in docs]
        self.len = [len(toks) for _, toks in docs]
        self.n = len(docs)
        self.avgdl = (sum(self.len) / self.n) if self.n else 0.0
        df: Counter = Counter()
        for tf in self.tf:
            df.update(tf.keys())
        self.idf = {t: math.log(1 + (self.n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def correct_typos(self, query_toks: list[str]) -> list[str]:
        """Map out-of-vocabulary tokens (>= 4 chars) to the closest indexed token (typo tolerance).

        Real retail words (textproc.PROTECTED) are never "corrected": "stock" must not become "stick"."""
        if not hasattr(self, "_vocab"):
            self._vocab = sorted(self.idf)
            self._typo_cache: dict[str, str | None] = {}
        out = []
        for t in query_toks:
            if t in self.idf or len(t) < 4 or t.isdigit() or t in textproc.PROTECTED or any(ch.isdigit() for ch in t):
                out.append(t)
                continue
            if t not in self._typo_cache:
                m = difflib.get_close_matches(t, self._vocab, n=1, cutoff=0.8)
                self._typo_cache[t] = m[0] if m else None
            out.append(self._typo_cache[t] or t)
        return out

    def search(self, query_toks: list[str], k: int = 5, min_score: float = 0.0) -> list[Hit]:
        if not self.n or not query_toks:
            return []
        query_toks = self.correct_typos(query_toks)
        q = Counter(query_toks)
        distinct = [t for t in q if t in self.idf]
        hits = []
        for i, tf in enumerate(self.tf):
            score = 0.0
            matched = []
            dl = self.len[i] or 1
            for t in distinct:
                f = tf.get(t)
                if not f:
                    continue
                matched.append(t)
                denom = f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
                # repeated query terms (e.g. via synonyms) count with diminishing weight
                score += self.idf[t] * (f * (self.k1 + 1)) / denom * (1 + 0.25 * (q[t] - 1))
            if score > min_score:
                hits.append(Hit(self.ids[i], score, len(matched) / max(1, len(set(query_toks))), matched))
        hits.sort(key=lambda h: (-h.score, h.id))
        return hits[:k]


def faq_tokens(faq: dict) -> list[str]:
    toks: list[str] = []
    q = textproc.tokens(faq.get("question", ""))
    kw = textproc.tokens(" ".join(faq.get("keywords") or []))
    toks += q * 3
    toks += kw * 3
    toks += textproc.tokens(faq.get("sub_category", ""))
    toks += textproc.tokens(faq.get("category", ""))
    toks += textproc.tokens(faq.get("answer", ""))
    return toks


class FAQRetriever:
    def __init__(self, faqs: list[dict]):
        self.faqs = faqs
        self.by_id = {f["id"]: f for f in faqs}
        self.canonical = {f["id"]: (f.get("duplicate_of") if f.get("duplicate_of") in self.by_id else f["id"]) for f in faqs}
        self.index = BM25Index([(f["id"], faq_tokens(f)) for f in faqs])

    def search(self, text: str, k: int = 5) -> list[Hit]:
        """Top-k hits; duplicate FAQ pairs are collapsed so they don't waste candidate slots."""
        hits = self.index.search(textproc.query_tokens(text), k=k + 4)
        seen, out = set(), []
        for h in hits:
            c = self.canonical.get(h.id, h.id)
            if c in seen:
                continue
            seen.add(c)
            out.append(h)
        return out[:k]

    def search_with_context(self, text: str, previous: str | None, k: int = 6) -> list[Hit]:
        """Current message first; if it is short/elliptical, blend in the previous user turn.

        The two ranked lists are merged with reciprocal-rank fusion (scores from
        different queries are not comparable, ranks are).
        """
        primary = self.search(text, k=k)
        if not previous:
            return primary
        short = len(textproc.tokens(text)) <= 4
        if not short and primary and primary[0].coverage >= 0.5:
            return primary
        blended = self.search(f"{text} {previous}", k=k)
        fused: dict[str, float] = {}
        best: dict[str, Hit] = {}
        for ranked in (primary, blended):
            for rank, h in enumerate(ranked):
                fused[h.id] = fused.get(h.id, 0.0) + 1.0 / (10 + rank)
                if h.id not in best or h.score > best[h.id].score:
                    best[h.id] = h
        order = sorted(fused, key=lambda i: (-fused[i], i))
        return [best[i] for i in order[:k]]
