"""Page-local rank fusion and field coverage. No publication or identity decisions."""
from __future__ import annotations

from collections import Counter
from math import log1p
import re
from typing import Sequence

from .evidence_signals import strong_signals
from .evidence_snippets import split_into_sentences_or_windows


_TOKEN = re.compile(r"[\u3400-\u9fff]|[^\W_\u3400-\u9fff]+")
_STOP = frozenset("the a an in are is of for to or from at and with on by as be".split())
_FIELD_WEIGHTS = {"deadline": 4, "fee": 3, "funding": 3, "date": 3,
                  "eligibility": 2, "location": 1, "application": 1}
_SUPPORT_TERMS = re.compile(
    r"\b(?:limited (?:number|funding|financial|support)|competitive|need[- ]based|financial need|"
    r"no (?:funding|grants?|scholarships?|financial)|not (?:covered|available)|"
    r"cover(?:s|ing)? (?:the )?(?:cost|travel|accommodation)|up to [€£$]\s*\d)", re.I,
)
_AUDIENCE_TERMS = re.compile(
    r"\b(?:open to|designed for|aimed at|intended for|who (?:can|may) apply|eligible to apply|"
    r"must (?:be enrolled|be registered|hold)|eligibility (?:criteria|requirements))\b", re.I,
)


def _terms(text: str) -> Counter[str]:
    return Counter(word for word in _TOKEN.findall(text.casefold()) if word not in _STOP)


def _bm25(docs: list[Counter[str]], query: str) -> list[float]:
    """BM25 over sibling blocks with positive IDF, k1=1.2 and b=0.75."""
    lengths = [sum(doc.values()) for doc in docs]
    average = sum(lengths) / max(1, len(docs)) or 1
    scores = [0.0] * len(docs)
    for term in _terms(query):
        df = sum(term in doc for doc in docs)
        if not df:
            continue
        idf = log1p((len(docs) - df + 0.5) / (df + 0.5))
        for i, doc in enumerate(docs):
            frequency = doc[term]
            if frequency:
                scale = 1.2 * (0.25 + 0.75 * lengths[i] / average)
                scores[i] += idf * frequency * 2.2 / (frequency + scale)
    return scores


def bm25(texts: Sequence[str], query: str) -> list[float]:
    return _bm25([_terms(text) for text in texts], query)


def reciprocal_rank_fusion(*scores: Sequence[float], k: int = 10) -> list[float]:
    """A tied score gets the same rank. Missing terms do not cast a lexical vote."""
    result = [0.0] * len(scores[0])
    for values in scores:
        previous = None
        for position, index in enumerate(sorted(range(len(values)), key=values.__getitem__, reverse=True), 1):
            if values[index] <= 0:
                break
            if previous != values[index]:
                rank, previous = position, values[index]
            result[index] += 1 / (k + rank)
    return result


def select_blocks(texts: list[str], queries: dict[str, str], similarities: dict[str, Sequence[float]],
                  threshold: float, limit: int) -> list[tuple[int, float]]:
    """Compare relevance inside one page. Use cosine, never a local RRF score, across pages."""
    if limit <= 0 or not texts:
        return []
    docs = [_terms(t) for t in texts]
    scores = [max(float(row[i]) for row in similarities.values()) for i in range(len(texts))]
    remaining = {i for i, score in enumerate(scores) if score >= threshold}
    fused = {}
    for name, query in queries.items():
        dense = [v if v >= threshold else 0.0 for v in similarities[name]]
        fused[name] = reciprocal_rank_fusion(dense, _bm25(docs, query))

    # Require the claim and the cue in the same window. A stray "funding"
    # in navigation cannot borrow a price or a negation four paragraphs later.
    signals = []
    support_terms = set()
    audience_terms = set()
    for index, text in enumerate(texts):
        fields = set()
        for sentence in split_into_sentences_or_windows(text):
            local = strong_signals(sentence)
            fields.update(local)
            if "funding" in local and _SUPPORT_TERMS.search(sentence):
                support_terms.add(index)
            if "eligibility" in local and "funding" not in local and _AUDIENCE_TERMS.search(sentence):
                audience_terms.add(index)
        signals.append(fields)
    focus = [strong_signals(text[:220]) & fields for text, fields in zip(texts, signals)]
    covered: set[str] = set()
    selected: list[tuple[int, float]] = []

    def priority(i: int):
        new = signals[i] - covered
        # A fee query should help select a charge, not win every other field too.
        relevance = max([fused["general"][i], *(fused[key][i] for key in sorted(new) if key in fused)])
        average = sum(values[i] for values in fused.values()) / len(fused)
        gain = sum(_FIELD_WEIGHTS.get(key, 1) for key in new)
        overlap = max((len(docs[i].keys() & docs[j].keys()) / max(1, len(docs[i].keys() | docs[j].keys()))
                       for j, _ in selected), default=0)
        focused = sum(_FIELD_WEIGHTS.get(key, 1) for key in focus[i] & new)
        # Distinguish an entitlement, cap or limitation from application
        # logistics. These are ranking hints, never an award classification.
        terms = 0.16 if "funding" in new and i in support_terms else 0
        # A participant description and a scholarship restriction can both
        # mention PhD students. Reserve a chance for the actual audience.
        if i in audience_terms and audience_terms.isdisjoint(j for j, _ in selected):
            terms += 0.10
        # Prefer a compact header containing both dates over an unrelated
        # discussion of methodology when the other fields are already covered.
        if {"deadline", "date"} <= focus[i] and not any({"deadline", "date"} <= focus[j] for j, _ in selected):
            terms += 0.10
        return (relevance + average + 0.05 * gain + 0.035 * focused + terms - 0.18 * overlap, scores[i], -i)

    while remaining and len(selected) < limit:
        pick = max(remaining, key=priority)
        selected.append((pick, scores[pick]))
        covered.update(signals[pick])
        remaining.remove(pick)
    return selected
