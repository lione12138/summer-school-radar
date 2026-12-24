"""Use HTML as a boundary map. Only the scanner's normalized text can supply evidence."""
from __future__ import annotations

from html.parser import HTMLParser
import re
from typing import Iterator

from .evidence_signals import strong_signals
from .models import Page
from .retrieval_language import has_programme_signal
from .utils import clean_space


_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_LABELS = _HEADINGS | {"summary", "dt", "caption"}
_BLOCKS = _LABELS | {"p", "li", "dd", "tr", "div", "article", "section", "details", "table"}
_IGNORE = {"script", "style", "noscript"}
_EXCLUDE = {"nav", "footer", "template"}
_TAGS = _BLOCKS | _EXCLUDE
_EDITION = re.compile(r"(?<!\d)20\d\d(?!\d)")


class _Layout(HTMLParser):
    """Collect short structural units in one pass, without retaining a second DOM."""

    def __init__(self):
        super().__init__()
        self.blocks: list[tuple[str, str]] = []
        self.kind = ""
        self.words: list[str] = []
        self.ignored = ""
        self.articles: list[int] = []

    def _flush(self):
        if self.words:
            self.blocks.append((self.kind, " ".join(self.words)))
            self.words.clear()

    def handle_starttag(self, tag, attrs):
        if self.ignored:
            return
        if tag in _IGNORE:
            self.ignored = tag
        elif self.kind not in _EXCLUDE and self.kind != "tr" and tag in _TAGS:
            self._flush()
            if tag == "article":
                self.articles.append(len(self.blocks))
                self.blocks.append(("break", ""))
            self.kind = tag

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored:
                self.ignored = ""
        elif tag == self.kind:
            self._flush()
            self.kind = ""
        if tag == "article" and self.articles:
            self._flush()
            start = self.articles.pop()
            # Websites often wrap every speaker's name/affiliation in an
            # article. Keep those small, fact-free cards in one section.
            if len(self.blocks) - start < 6:
                card = " ".join(value for _, value in self.blocks[start + 1:])
                if (len(card) < 260 and not any(c.isdigit() for c in card)
                        and not has_programme_signal(card) and not strong_signals(card)):
                    self.blocks[start] = ("card", "")
                    return
            self.blocks.append(("break", ""))

    def handle_data(self, data):
        if not self.ignored and (value := clean_space(data)):
            self.words.append(value)

    def close(self):
        super().close()
        self._flush()


def _aligned(layout: _Layout, text: str) -> list[tuple[str, str]]:
    """Discovery may retain just one article and remove the navigation inside it."""
    for omit_nav in (False, True):
        blocks = [b for b in layout.blocks if not (omit_nav and b[0] in _EXCLUDE)]
        flat = " ".join(value for _, value in blocks if value)
        start = flat.find(text)
        if start < 0:
            continue
        end = start + len(text)
        pos = 0
        aligned = []
        for tag, value in blocks:
            if pos >= end:
                break
            if not value:
                if pos >= start:
                    aligned.append((tag, ""))
                continue
            stop = pos + len(value)
            if stop > start:
                part = text[max(0, pos - start):stop - start]
                aligned.append(("break", "") if tag in _EXCLUDE else (tag, part))
            pos = stop + 1
        return aligned
    return []


def _sections(blocks: list[tuple[str, str]], limit: int, overlap: int) -> Iterator[str | None]:
    """Keep a label and its following paragraphs together when they fit."""
    current = ""
    tail = ""
    has_body = False
    for tag, value in blocks:
        # A grant cap such as "up to €500 for ... an EMBO Practical Course"
        # belongs with the preceding terms. A dated catalogue entry stands alone.
        boundary = tag == "break" or (
            (tag in _HEADINGS or tag in {"tr", "li"} and _EDITION.search(value))
            and has_programme_signal(value) and (has_body or value not in current)
        )
        label = tag in _LABELS and (
            has_body or len(current) > limit // 5 or tag in {"dt", "summary"} or value.endswith("?")
        )
        if current and (boundary or label or len(current) + 1 + len(value) > limit):
            yield current
            # A forced split between adjacent paragraphs may separate a price
            # or award from its terms. Carry only whole paragraphs within budget.
            current = tail if not (boundary or label) and tag == "p" and len(tail) + 1 + len(value) <= limit else ""
            tail = current
            has_body = False
        if boundary:
            yield None
        if value:
            current = f"{current} {value}" if current else value
            has_body |= tag in {"p", "li", "tr", "dd"}
            if tag == "p" and len(value) <= overlap:
                tail = f"{tail} {value}" if tail and len(tail) + 1 + len(value) <= overlap else value
            else:
                tail = ""
    if current:
        yield current


def section_chunks(page: Page, chunk_size_chars: int, chunk_overlap_chars: int) -> list[str]:
    """Pack adjacent short sections without crossing articles or repeating table headers."""
    from .semantic import chunk_text

    text = clean_space(page.text)
    if not text or not page.html or not 0 <= chunk_overlap_chars < chunk_size_chars:
        return chunk_text(text, chunk_size_chars, chunk_overlap_chars)
    layout = _Layout()
    try:
        layout.feed(page.html)
        layout.close()
    except (AssertionError, ValueError):
        # HTMLParser can reject malformed declarations on an otherwise readable page.
        return chunk_text(text, chunk_size_chars, chunk_overlap_chars)
    blocks = _aligned(layout, text)
    if not blocks:
        return chunk_text(text, chunk_size_chars, chunk_overlap_chars)

    chunks = []
    current = ""
    for section in _sections(blocks, chunk_size_chars, chunk_overlap_chars):
        if current and (section is None or len(current) + 1 + len(section) > chunk_size_chars):
            chunks.append(current)
            current = ""
        if section is None:
            continue
        if len(section) > chunk_size_chars:
            chunks.extend(chunk_text(section, chunk_size_chars, chunk_overlap_chars))
        else:
            current = f"{current} {section}" if current else section
    if current:
        chunks.append(current)
    return chunks
