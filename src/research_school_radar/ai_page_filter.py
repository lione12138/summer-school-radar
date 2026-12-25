from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

from .evidence_signals import strong_signals
from .models import Candidate, Page
from .retrieval_language import dated_training_call, has_programme_signal
from .programme_scope import academic_call
from .run_date import current_date
from .semantic import SemanticChunk
from .utils import clean_space


_LIST_TITLE_RE = re.compile(
    r"^(home|events?|news(?: & events)?)$|"
    r"\b((?:summer|winter|spring|fall|autumn|training|doctoral|field) schools|"
    r"course catalogue|calendar of events|scientific calendar|"
    r"school (?:calendar|archive|directory|listings)|upcoming events|all events|testimonials|"
    r"funding opportunities|grant opportunities|people|staff directory)\b",
    flags=re.IGNORECASE,
)
_GENERIC_TITLE_RE = re.compile(r"^[\w .&-]+(?:university|institute|centre|center)$|\bscholarships\b", re.I)
_GENERIC_URL_RE = re.compile(
    r"/(?:category|tag|people|staff|calendar|archive|testimonials|scholarships?|templates)(?:/|$)|"
    r"/(?:news|events)(?:/page/\d+|/20\d{2}(?:/\d{1,2})?|/upcoming|/past|/all)?/?$|"
    r"/(?:summer-schools|training-schools|short-course-catalogue)/?$",
    flags=re.IGNORECASE,
)
_ARTICLE_RE = re.compile(r"/(?:news|events)/", re.I)
_VIRTUAL_TITLE_RE = re.compile(
    r"\b(?:virtual|online(?:[- ]only)?) (?:summer|winter|spring|fall|autumn|training|doctoral|field) school\b", re.I
)
_CALL_RE = re.compile(
    r"\b(?:apply (?:by|for|now|online)|(?:applications?|registration) (?:are |is )?(?:now )?open)\b", re.I
)
_DETAIL_RE = re.compile(
    r"\b(application deadline|applications? (?:are|is|open|close|closed)|apply(?: now| by)?|"
    r"registration|register|programme dates|program dates|course dates|fee|tuition|funding|"
    r"scholarship|bursary|eligibility|participants?)\b",
    flags=re.IGNORECASE,
)
_YEAR_RE = re.compile(r"(?<!\d)20\d{2}(?!\d)")


@dataclass(frozen=True, slots=True)
class LLMPageFilterResult:
    chunks: list[SemanticChunk]
    stats: dict[str, object]


def _listing(path: str, title: str) -> bool:
    # A named programme may share its title with a university suffix.
    return bool(_GENERIC_URL_RE.search(path) or _LIST_TITLE_RE.search(title)
                or (_GENERIC_TITLE_RE.search(title) and not has_programme_signal(title)))


def earliest_rejection(page: Page, candidates: list[Candidate], *, today: date) -> str:
    """Save ranking slots only for clear rejections. A publication year is not an edition."""
    title = clean_space(page.title)
    if _listing(urlsplit(page.url).path, title):
        return "listing_or_generic_page"
    matching = [c for c in candidates if page.url in (c.source_url, c.application_link)]
    if any(not _candidate_is_past(c, today) for c in matching):
        return ""
    years = {int(year) for year in _YEAR_RE.findall(title)}
    if not matching and not years:
        return ""
    latest = max(years.union(int(year) for year in _YEAR_RE.findall(page.text)), default=0)
    if years and latest < today.year and has_programme_signal(title):
        return "past_explicit_year"
    if matching:
        # A previous edition can share its page with a new call. Leave any
        # potentially newer year for the post-ranking evidence check.
        known_years = [d.year for c in matching for d in (c.deadline, c.status_reference_start) if d]
        if latest <= max(known_years, default=0):
            return "past_candidate"
    return ""


def filter_llm_pages(
    chunks: list[SemanticChunk],
    candidates: list[Candidate],
    *,
    today: date | None = None,
) -> LLMPageFilterResult:
    current = today or current_date(date.today)
    by_page: dict[str, list[SemanticChunk]] = defaultdict(list)
    for chunk in chunks:
        by_page[chunk.page_url].append(chunk)
    candidates_by_url: dict[str, list[Candidate]] = defaultdict(list)
    for candidate in candidates:
        candidates_by_url[candidate.source_url].append(candidate)
        if candidate.application_link:
            candidates_by_url[candidate.application_link].append(candidate)

    accepted_urls: set[str] = set()
    rejected: Counter[str] = Counter()
    for page_url, page_chunks in by_page.items():
        reason = llm_page_rejection_reason(
            page_url,
            page_chunks,
            candidates_by_url.get(page_url, []),
            today=current,
        )
        if reason:
            rejected[reason] += 1
        else:
            accepted_urls.add(page_url)
    return LLMPageFilterResult(
        chunks=[chunk for chunk in chunks if chunk.page_url in accepted_urls],
        stats={
            "pages_before": len(by_page),
            "pages_after": len(accepted_urls),
            "pages_rejected": sum(rejected.values()),
            "rejected": dict(sorted(rejected.items())),
        },
    )


def llm_page_rejection_reason(
    page_url: str,
    chunks: list[SemanticChunk],
    candidates: list[Candidate],
    *,
    today: date,
) -> str:
    title = clean_space(chunks[0].page_title if chunks else "")
    path = urlsplit(page_url).path or "/"
    text = clean_space(" ".join(chunk.text for chunk in chunks))
    combined = f"{title} {text}"
    article = _ARTICLE_RE.search(path)
    # The programme period and the supervision requirement can occur in
    # different blocks. Require the same page's scanner-validated cohort.
    cohort = academic_call(title, page_url) and any(
        c.type == "summer_research_programme" and c.source_url == page_url for c in candidates
    )
    if _listing(path, title) or (article and not (cohort or has_programme_signal(title))):
        return "listing_or_generic_page"
    years = [int(value) for value in _YEAR_RE.findall(combined)]
    if years and max(years) < today.year:
        return "past_explicit_year"
    if candidates and all(_candidate_is_past(candidate, today) for candidate in candidates):
        return "past_candidate"
    if not cohort and not has_programme_signal(combined) and not dated_training_call(title, text):
        return "weak_programme_signal"
    if _VIRTUAL_TITLE_RE.search(title) and not re.search(r"\b(?:hybrid|in[- ]person|on[- ]site)\b", combined, re.I):
        return "virtual_programme"
    # News and event collections also contain profiles and retrospective
    # stories. A child page needs a specific call or concrete field evidence.
    if article:
        if not (_CALL_RE.search(text) or strong_signals(text) & {"deadline", "application", "fee", "funding"}):
            return "weak_detail_signal"
    # An isolated price or date on a generic page may be a navigation item
    # or a different call. Use the extra language cues on named programmes.
    elif not (_DETAIL_RE.search(text) or has_programme_signal(title) and strong_signals(text)):
        return "weak_detail_signal"
    return ""


def _candidate_is_past(candidate: Candidate, today: date) -> bool:
    if candidate.deadline_status == "closed":
        return True
    if candidate.deadline is not None:
        return candidate.deadline < today
    start = candidate.status_reference_start
    return start is not None and start < today
