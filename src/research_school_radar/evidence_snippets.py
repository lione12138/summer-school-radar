"""Budget evidence by field, preserving the exact source and any attached conditions."""
from __future__ import annotations

import re
from typing import Any

from .evidence_signals import detect_signals, strong_signals
from .utils import clean_space


_BOILERPLATE_RE = re.compile(
    r"\b(cookie|privacy policy|follow us|newsletter|subscribe|terms of use|"
    r"social media|all rights reserved|javascript|enable cookies)\b",
    flags=re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"[.!?](?=\s)|[。！？]")
_ABBREVIATION = re.compile(
    r"\bU\.S\.(?=\s+(?i:citizens?|citizenship|nationals?|passport|permanent|residents?|"
    r"colleges?|universit(?:y|ies)|institutions?)\b)|"
    r"(?i:\b(?:ph\.d|[mb]\.\s?sc|[mb](?=\.\s+Sc)|i\.?e|e\.g|dr|prof))\.(?=\s+\w)|"
    r"(?:^|[;:]\s+)(?:I{1,3}|IV|VI{0,3}|IX|X)\.(?=\s+\w)"
)
_DATE_BREAK = re.compile(
    r"(?:\d\.\s+[^\W\d_]+\s+20\d\d\b|(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.\s+\d)", re.I,
)
_SOURCE_MARKER_RE = re.compile(r"^\[Official source page:\s*(https?://[^\]]+)\]\s*", re.I)
_QUALIFIER = re.compile(
    r"^(?:(?:no[,.]|only\b|however\b|except\b|unless\b|subject to\b|limited to\b|this (?:offer|support|fee|"
    r"applies|covers|does not|is (?:limited|not))|(?:all others|other participants|non[- ]members)\b|"
    r"(?:the )?registration fee (?:for|covers)|(?:travel|accommodation) expenses|"
    r"this (?:requires|is only available)|(?:accommodation|meals|lodging) (?:will be|is|are) provided|"
    r"(?:online|in[- ]person|on[- ]site) (?:modality|rate|fee)|if the (?:scholarship|grant|award)|"
    r"the (?:school|course|organisers?|organizers?) will not (?:cover|reimburse)|"
    r"(?:the )?(?:students|participants) will receive (?:a |an )?(?:salary|stipend|grant)|"
    r"(?:possess|demonstrate) (?:a |an )?(?:strong|good|working|excellent|advanced) |"
    r"they (?:are expected to|must|should|need to)|(?:students|participants) (?:must|should) have|"
    r"(?:students|participants) (?:are responsible for|need to pay)|"
    r"the (?:directors?|organisers?|organizers?) will consider (?:requests|applications)|"
    r"(?:one|two|three|\d+)(?: \(\d+\))? (?:full )?registration fee waivers?|"
    r"(?:the |it )?does not include|(?:travel|meals|accommodation|flights?) "
    r"(?:is |are )?not (?:included|covered)|(?:applicants|participants) must|priority (?:is|will be) given)|"
    r"仅限|不含|不包括|但仅|仅适用|ただし|ただし、)",
    re.I,
)
_PENALTY = re.compile(r"\b(?:cancellation|refund|administrative cost|late payment)\b", re.I)


def sentence_ends(text: str) -> list[int]:
    """Offsets into the unmodified text, excluding dates and academic abbreviations."""
    protected = {text.index(".", m.start(), m.end()) for m in _DATE_BREAK.finditer(text)}
    protected.update(m.end() - 1 for m in _ABBREVIATION.finditer(text))
    return [m.end() for m in _SENTENCE_END.finditer(text) if m.start() not in protected]


def split_into_sentences_or_windows(text: str, *, max_chars: int = 450) -> list[str]:
    """All returned strings are contiguous in the same whitespace-normalized source."""
    cleaned = clean_space(text)
    if not cleaned or max_chars <= 0:
        return []
    result = []
    start = 0
    ends = sentence_ends(cleaned)
    for end in [*ends, len(cleaned)]:
        separator = " " if cleaned[start:start + 1] == " " else ""
        sentence = cleaned[start:end].strip()
        start = end
        if not sentence:
            continue
        sessions = (result and re.match(r"session\s+\d+[:.]", sentence, re.I)
                    and re.search(r"\bsession\s+\d+[:.]", result[-1], re.I))
        if result and (_QUALIFIER.match(sentence) or result[-1].endswith(("?", "？")) or sessions):
            # Retain a negative answer or a geographically restricted benefit with its claim.
            previous = result[-1]
            joined = previous + separator + sentence
            if (len(joined) <= max_chars and detect_signals(previous)
                    and not _BOILERPLATE_RE.search(joined)):
                result[-1] = joined
                continue
        if len(sentence) <= max_chars:
            result.append(sentence)
        else:
            # Flattened HTML can put a complete requirement at the tail of
            # a long heading. Keep that clause intact for a following condition.
            tail = re.search(r"\b(?:participants|students|applicants|candidates) (?:should|must|need to)\b",
                             sentence[-max_chars:], re.I)
            cut = len(sentence) - max_chars + tail.start() if tail else len(sentence)
            result.extend(_windows(sentence[:cut], size=max_chars, overlap=min(110, max_chars // 3)))
            if tail:
                result.append(sentence[cut:])
    return result


def build_evidence_snippets(chunks: list[Any], max_snippets: int = 20, max_chars: int = 450) -> list[dict]:
    if max_snippets <= 0 or max_chars <= 0:
        return []
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for chunk in chunks:
        page_url = _chunk_attr(chunk, "page_url", "")
        chunk_index = int(_chunk_attr(chunk, "chunk_index", 0) or 0)
        text = str(_chunk_attr(chunk, "text", "") or "")
        marker = _SOURCE_MARKER_RE.match(text)
        evidence_page_url = marker.group(1) if marker else str(page_url)
        if marker:
            text = text[marker.end():]
        for snippet in split_into_sentences_or_windows(text, max_chars=max_chars):
            # A skip link may sit between the title and a labelled date.
            snippet = re.split(r"\bskip to main content\b", snippet, flags=re.I)[-1].strip()
            key = (evidence_page_url, snippet.casefold())
            if key in seen or _BOILERPLATE_RE.search(snippet):
                continue
            seen.add(key)
            strong = strong_signals(snippet)
            if not strong and len(snippet.split()) < 4:
                continue
            signals = detect_signals(snippet)
            signals.extend(sorted(strong.difference(signals)))
            if not signals:
                continue
            candidates.append({
                "page_url": evidence_page_url, "chunk_index": chunk_index, "text": snippet,
                "signals": signals, "_strong": strong,
            })

    # A page can have dozens of rates. Reserve slots for the best concrete
    # evidence of each field before filling the remainder by relevance.
    candidates.sort(key=_snippet_priority, reverse=True)
    covered: set[str] = set()
    reserved, remainder = [], []
    for item in candidates:
        concrete = item.pop("_strong")
        if concrete.difference(covered):
            reserved.append(item)
            covered.update(concrete)
        else:
            remainder.append(item)
    result = (reserved + remainder)[:max_snippets]
    for index, item in enumerate(result, start=1):
        item["id"] = f"E{index}"
    return result


def _chunk_attr(chunk: Any, name: str, default: Any) -> Any:
    if isinstance(chunk, dict):
        return chunk.get(name, default)
    return getattr(chunk, name, default)


def _snippet_priority(item: dict[str, Any]) -> tuple[int, int, int]:
    fields = item["_strong"]
    text = item["text"]
    direct = len(fields.intersection({"deadline", "fee", "funding"}))
    if _PENALTY.search(text):
        direct -= 2
    return direct, len(fields), len(item["signals"])


def _windows(text: str, *, size: int, overlap: int) -> list[str]:
    windows = []
    step = max(1, size - overlap)
    for start in range(0, len(text), step):
        end = start + size
        window = text[start:end]
        # The overlap carries the complete value. Never turn a cut through
        # "EUR 1500" into the different, seemingly supported charge "EUR 150".
        if start and text[start - 1].isdigit():
            window = re.sub(r"^[\d,.]+", "", window)
        if end < len(text) and re.match(r"[,.]?\d", text[end:end + 2]):
            window = re.sub(r"[\d,.]+$", "", window)
        if window.strip():
            windows.append(window.strip())
        if start + size >= len(text):
            break
    return windows
