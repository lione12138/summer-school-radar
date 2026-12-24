from __future__ import annotations

import re
import unicodedata
from datetime import date
from difflib import SequenceMatcher
from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .evidence import document_key, evidence_url, record_origin
from .filter import apply_hard_filters
from .financial_normalization import recommendation_funding, financial_terms
from .models import Candidate
from .run_date import current_date
from .utils import DISPLAY_MIN_DURATION_DAYS


def rank_candidates(candidates: list[Candidate], *, profile: dict | None = None) -> list[Candidate]:
    """Merge duplicate facts, then derive filters and ranking from final facts.

    The preliminary score only chooses the most complete representative during
    deduplication. Merging can add a deadline, funding, or fee, so every
    surviving record is scored again; callers with a profile also get all hard
    filter fields recomputed from those merged facts.
    """
    for candidate in candidates:
        _update_score(candidate, profile)
    merged = _dedupe_candidates(candidates)
    for candidate in merged:
        if profile is not None:
            apply_hard_filters(candidate, profile)
        _update_score(candidate, profile)
    return sorted(merged, key=lambda item: item.score, reverse=True)


def _update_score(candidate: Candidate, profile: dict | None = None) -> None:
    candidate.score, candidate.score_explanation = score_candidate(candidate, profile)
    candidate.recommendation_reason = "; ".join(candidate.score_explanation[:4])


def score_candidate(candidate: Candidate, profile: dict | None = None) -> tuple[float, list[str]]:
    score = 0.0
    reasons: list[str] = []

    if recommendation_funding(candidate):
        funding_score = 20
        if "travel grant" in candidate.funding_type:
            funding_score += 5
        if "tuition waiver" in candidate.funding_type:
            funding_score += 5
        score += funding_score
        reasons.append(f"funding evidence: {', '.join(candidate.funding_type)}")
    maximum_fee = float((profile or {}).get("financial_access", {}).get("maximum_unfunded_fee_eur", 400))
    if (not recommendation_funding(candidate) and candidate.fee_eur is not None
            and candidate.fee_eur <= maximum_fee and financial_terms(candidate).fee_status != 'provisional'):
        score += 12
        reasons.append(f"low fee: approximately EUR {candidate.fee_eur:.0f}")

    if candidate.deadline_status == "open":
        score += 15
        reasons.append("deadline appears open")
    elif candidate.deadline_status == "uncertain":
        score += 4

    if candidate.duration_days:
        # A four-day intensive school can still be a substantial training
        # format, while shorter events retain only a small duration score.
        if candidate.duration_days >= DISPLAY_MIN_DURATION_DAYS:
            score += min(candidate.duration_days, 20)
            reasons.append(f"{candidate.duration_days} days")
        else:
            score += candidate.duration_days / 2

    if candidate.region_priority == "priority":
        score += 12
        reasons.append("priority region")
    elif candidate.region_priority in {"supplementary", "global"}:
        score += 5

    if candidate.source_layer in {"1", "1.5"}:
        score += 10
        reasons.append(f"trusted source layer {candidate.source_layer}")
    elif candidate.source_layer == "2":
        score += 5

    if candidate.mode in {"in-person", "hybrid"}:
        score += 10
        reasons.append(candidate.mode)

    if candidate.target_level != "uncertain":
        score += 8
        reasons.append(f"target level: {candidate.target_level}")

    # Topics are descriptive facets, not a proxy for opportunity quality. Keep
    # them in the explanation without rewarding pages that happen to mention
    # more taxonomy terms.
    if candidate.topic_keywords:
        reasons.append(f"topics: {', '.join(candidate.topic_keywords[:4])}")

    failures = [*candidate.failed_hard_conditions, *candidate.failed_recommendation_conditions]
    if failures:
        score -= 8 * len(failures)
        reasons.append("near-match only: " + "; ".join(failures))

    return max(score, 0.0), reasons


@lru_cache(maxsize=2048)
def _ranking_url(url: str) -> str:
    """Allow tracking variants without changing canonical_url used by historical IDs."""
    if not url:
        return ""
    parts = urlsplit(document_key(url))
    query = "&".join(p for p in parts.query.split("&") if p.partition("=")[0].lower() != "ref")
    fragment = "" if parts.fragment.lower() == "apply" else parts.fragment
    return urlunsplit((parts.scheme, parts.netloc.removeprefix("www."), parts.path.rstrip("/") or "/", query, fragment))


def dedupe_approved(candidates: list[Candidate]) -> list[Candidate]:
    """Prefer an eligible registry copy over an approved discovery duplicate.

    Called after the publication gates. Keep the original ordering and all
    approved facts of the selected record, never composing a new record.
    """
    kept = [c for c in candidates if c.source_layer != "discovery"]
    duplicates = set()
    for index, candidate in enumerate(candidates):
        if candidate.source_layer != "discovery" or not candidate.discovery_verified:
            continue
        if any(_same_approved_edition(candidate, other) for other in kept):
            duplicates.add(index)
        else:
            kept.append(candidate)
    return [c for i, c in enumerate(candidates) if i not in duplicates]


def _same_approved_edition(a: Candidate, b: Candidate) -> bool:
    if a.identity_key and b.identity_key:
        return a.identity_key == b.identity_key
    if not a.start_date or not a.end_date or (a.start_date, a.end_date) != (b.start_date, b.end_date):
        return False
    if not _locations_compatible(a.location, b.location) or _distinct_document_sections(a, b):
        return False
    return _ranking_url(a.source_url) == _ranking_url(b.source_url) or (
        _normalise(a.title) == _normalise(b.title) and _normalise(a.organizer) == _normalise(b.organizer)
    )


def _dedupe_candidates(candidates: list[Candidate]) -> list[Candidate]:
    """Remove duplicates that arrive via different URLs, sources, or title
    variants. Runs on every scan, keeping the highest-scoring representative."""
    # Stage 1: collapse identical structured identities, or URL variants when
    # the collector has no stronger identity (tracking params/fragments/etc.).
    best_by_key: dict[str, Candidate] = {}
    discovery: dict[tuple[str, str, bool], Candidate] = {}
    for candidate in candidates:
        if candidate.source_layer == "discovery":
            # Audit each search document independently. A repeated fetch can
            # select one whole copy, never lend its facts or verified status.
            doc = (candidate.identity_key, document_key(candidate.source_url), candidate.discovery_verified)
            if doc not in discovery or candidate.score > discovery[doc].score:
                discovery[doc] = candidate
            continue
        key = (
            f"identity:{candidate.identity_key}"
            if candidate.identity_key
            else f"url:{_ranking_url(candidate.source_url)}"
        )
        current = best_by_key.get(key)
        if current is None:
            best_by_key[key] = candidate
        elif candidate.score > current.score:
            _merge_into(candidate, current)
            best_by_key[key] = candidate
        else:
            _merge_into(current, candidate)

    # Stage 2: collapse the same event reported under different titles or by
    # different sources, confirmed by matching dates. Highest score wins, but the
    # surviving record is enriched with any fields the duplicate had and it
    # lacked (e.g. an official site that lists the deadline an aggregator omits).
    kept: list[Candidate] = []
    for candidate in sorted(best_by_key.values(), key=lambda item: item.score, reverse=True):
        match = next((other for other in kept if _same_opportunity(candidate, other)), None)
        if match is None:
            kept.append(candidate)
        else:
            _merge_into(match, candidate)
    return [*kept, *discovery.values()]


def _merge_into(primary: Candidate, other: Candidate) -> None:
    """Fill fields the primary (higher-scoring) record is missing from a merged
    duplicate, so cross-source records combine into the most complete one."""
    # A record without a structured identity may be the highest-scoring copy of
    # a catalogue item.  Once it is matched to that item it must inherit the
    # identity; otherwise it can act as a bridge and later absorb a different
    # catalogue item with a similar title and the same dates.
    if not primary.identity_key and other.identity_key:
        primary.identity_key = other.identity_key
    if not primary.programme_key and other.programme_key:
        primary.programme_key = other.programme_key
    if other.sessions:
        original_duration = max((s.duration_days for s in primary.sessions), default=0)
        sessions = {}
        for session in [*primary.sessions, *other.sessions]:
            key = (session.name, session.start_date, session.end_date)
            existing = sessions.get(key)
            if existing is None or (existing.application_deadline is None and session.application_deadline is not None):
                sessions[key] = session
        primary.sessions = sorted(
            sessions.values(),
            key=lambda session: (session.start_date, session.end_date, session.name),
        )
        primary.duration_days = max(session.duration_days for session in primary.sessions)
        if primary.duration_days > original_duration:
            primary.duration_evidence = other.duration_evidence
            record_origin(primary, "duration", evidence_url(other, "duration"))
    # A "closed" status (applications-closed text) is a hard signal and must
    # never be overwritten by a duplicate's open/uncertain status — otherwise a
    # closed event could be resurrected as open.
    if primary.deadline is None and other.deadline is not None and primary.deadline_status != "closed":
        primary.deadline = other.deadline
        primary.deadline_evidence = other.deadline_evidence
        record_origin(primary, "deadline", evidence_url(other, "deadline"))
        if other.deadline_status:
            primary.deadline_status = other.deadline_status
    primary_has_future_open_deadline = (
        primary.deadline_status == "open" and primary.deadline is not None and primary.deadline >= current_date(date.today)
    )
    if (
        primary.deadline_status not in {"closed", "not_open"}
        and other.deadline_status in {"closed", "not_open"}
        and not primary_has_future_open_deadline
    ):
        primary.deadline_status = other.deadline_status
        if primary.deadline is None:
            primary.deadline_evidence = other.deadline_evidence
            record_origin(primary, "deadline", evidence_url(other, "deadline"))
        else:
            record_origin(primary, "deadline_status", evidence_url(other, "deadline"))
    if primary.start_date is None and other.start_date is not None:
        primary.start_date = other.start_date
        record_origin(primary, "start_date", evidence_url(other, "start_date"))
    if primary.end_date is None and other.end_date is not None:
        primary.end_date = other.end_date
        record_origin(primary, "end_date", evidence_url(other, "end_date"))
    if primary.duration_days is None and other.duration_days is not None:
        primary.duration_days = other.duration_days
        primary.duration_evidence = other.duration_evidence
        record_origin(primary, "duration", evidence_url(other, "duration"))
    if not primary.location and other.location:
        primary.location = other.location
        record_origin(primary, "location", evidence_url(other, "location"))
    if (primary.mode == "uncertain" and other.mode != "uncertain") or (
        other.mode == "hybrid" and primary.mode != "hybrid"
    ):
        primary.mode = other.mode
        primary.mode_evidence = other.mode_evidence
        record_origin(primary, "mode", evidence_url(other, "mode"))
    elif {primary.mode, other.mode} == {"online", "in-person"}:
        # Two official/supplemental pages may describe different attendance
        # tracks of the same event. Preserve the on-site option without
        # pretending the programme is exclusively in person.
        onsite, online = (primary, other) if primary.mode == "in-person" else (other, primary)
        record_origin(primary, "online_track", evidence_url(online, "mode"))
        record_origin(primary, "mode", evidence_url(onsite, "mode"))
        primary.mode, primary.mode_evidence = "hybrid", onsite.mode_evidence
    # An explicit self-payment/no-funding statement is stronger than a vague
    # positive found on a duplicate page. Precision matters here: otherwise a
    # higher-scoring false positive can erase the official cost responsibility.
    if other.funding_available is False and (primary.funding_available is not False or not primary.funding_evidence):
        primary.funding_available = False
        primary.funding_type = []
        primary.funding_scope = ""
        primary.funding_evidence = other.funding_evidence
        record_origin(primary, "funding", evidence_url(other, "funding"))
    elif primary.funding_available is None and other.funding_available is True:
        primary.funding_available = True
        primary.funding_type = list(other.funding_type)
        primary.funding_scope = other.funding_scope
        primary.funding_evidence = other.funding_evidence
        record_origin(primary, "funding", evidence_url(other, "funding"))
        if excerpt := other.evidence_excerpts.get("funding_scope"):
            primary.evidence_excerpts["funding_scope"] = excerpt
            primary.evidence_sources["funding_scope"] = evidence_url(other, "funding_scope")
    if primary.fee_eur is None and other.fee_eur is not None and not primary.has_tiered_fee:
        primary.fee, primary.fee_eur = other.fee, other.fee_eur
        primary.fee_evidence = other.fee_evidence
        record_origin(primary, "fee", evidence_url(other, "fee"))


def _canonical_url(url: str) -> str:
    if not url:
        return ""
    parts = urlsplit(url.strip())
    host = parts.hostname or ""
    if host.startswith("www."):
        host = host[4:]
    path = parts.path.rstrip("/") or "/"
    tracking = {"fbclid", "gclid", "msclkid", "mc_cid", "mc_eid", "ref", "source"}
    query = urlencode(
        sorted(
            (key, value)
            for key, value in parse_qsl(parts.query)
            if not key.lower().startswith("utm_") and key.lower() not in tracking
        )
    )
    return urlunsplit((parts.scheme.lower() or "https", host.lower(), path, query, ""))


def canonical_url(url: str) -> str:
    """Public wrapper for matching records across scanner, overrides, and review data."""
    return _canonical_url(url)


def _distinct_document_sections(a: Candidate, b: Candidate) -> bool:
    first, second = urlsplit(_ranking_url(a.source_url)), urlsplit(_ranking_url(b.source_url))
    return first[:3] == second[:3] and first[3:] != second[3:]


def _same_opportunity(a: Candidate, b: Candidate) -> bool:
    # Structured-source identities are authoritative. Distinct catalogue IDs
    # can legitimately have nearly identical names and the same teaching dates.
    if a.identity_key and b.identity_key and a.identity_key != b.identity_key:
        return False
    if _distinct_document_sections(a, b):
        return False
    similarity = _title_similarity(a.title, b.title)
    # Different start dates mean different editions or sibling events, even if a
    # shared series deadline coincides — never merge those.
    if a.start_date is not None and b.start_date is not None and a.start_date != b.start_date:
        return False
    # Two known, incompatible locations mean different events — e.g. sibling
    # summer schools of the same series held in different cities, which can
    # otherwise score high on title similarity and share a week.
    if not _locations_compatible(a.location, b.location):
        return False
    same_start = a.start_date is not None and a.start_date == b.start_date
    same_end = a.end_date is not None and a.end_date == b.end_date
    same_deadline = a.deadline is not None and a.deadline == b.deadline
    if same_start and same_end and _supplemental_page_pair(a, b):
        return True
    # An identical date span is a strong signal of the same event even when two
    # sources title it differently (an official site vs an aggregator listing).
    if same_start and same_end and similarity >= 0.75:
        return True
    if similarity < 0.85:
        return False
    if same_start or same_deadline:
        return True
    # Without any shared date, only merge near-identical titles from the same
    # organizer (e.g. the same page reached two ways).
    return similarity >= 0.92 and _normalise(a.organizer) == _normalise(b.organizer)


# Coarse region placeholders used as a location fallback. They are not real
# venues, so they must not be treated as a conflicting place during dedup.
_COARSE_LOCATIONS = {
    "europe",
    "continental europe",
    "global",
    "worldwide",
    "online",
    "various",
    "multiple locations",
    "north america",
    "south america",
    "latin america",
    "asia",
    "east asia",
    "southeast asia",
    "south asia",
    "africa",
    "middle east",
    "uk",
    "united kingdom",
    "australia and new zealand",
}


def _locations_compatible(a: str, b: str) -> bool:
    """True when two locations could be the same place. Unknown (empty) or a
    coarse region placeholder on either side counts as compatible; otherwise one
    must contain the other."""
    fa, fb = _fold(a), _fold(b)
    if not fa or not fb or fa in _COARSE_LOCATIONS or fb in _COARSE_LOCATIONS:
        return True
    return fa == fb or fa in fb or fb in fa


def _supplemental_page_pair(a: Candidate, b: Candidate) -> bool:
    """Same-site application/fee pages are supporting pages, not new events."""
    parts_a, parts_b = urlsplit(a.source_url), urlsplit(b.source_url)
    host_a = (parts_a.hostname or "").removeprefix("www.").lower()
    host_b = (parts_b.hostname or "").removeprefix("www.").lower()
    if not host_a or host_a != host_b:
        return False
    supplemental = re.compile(
        r"(?:^|/)(?:apply|application|registration|fees?|funding|practical-information)(?:/|$)",
        re.I,
    )
    return bool(supplemental.search(parts_a.path) or supplemental.search(parts_b.path))


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower().strip()


def _title_similarity(a: str, b: str) -> float:
    title_a, title_b = _normalise_title(a), _normalise_title(b)
    if not title_a or not title_b:
        return 0.0
    if title_a in title_b or title_b in title_a:
        return 1.0
    return SequenceMatcher(None, title_a, title_b).ratio()


def _normalise_title(value: str) -> str:
    lowered = re.sub(r"\b\d{4}\b", "", value.lower())
    return " ".join(re.sub(r"[^a-z0-9]+", " ", lowered).split())


def _normalise(value: str) -> str:
    return " ".join(value.lower().replace("|", " ").split())
