from __future__ import annotations

import hashlib
import re
from copy import deepcopy
from datetime import date
from typing import Any

from .curated import RepointedCandidate
from .run_date import current_date
from .models import Candidate
from .programme_sessions import duration_bounds_fields
from .topic_taxonomy import primary_topic_keywords
from .localization import financial_summary_zh
from .site_components import financial_summary_short, public_location
from .site_paths import candidate_detail_href, slug
from .urls import safe_external_url


PROGRAMME_CATALOG_SCHEMA_VERSION = 1
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_EDITION_RE = re.compile(
    r"(?:\(|\b)(?:\d{1,2}(?:st|nd|rd|th)?\s+edition|edition\s+\d{1,2})(?:\)|\b)",
    flags=re.IGNORECASE,
)
_ZH_YEAR_RE = re.compile(r"(?:19|20)\d{2}(?:\s*年)?")
_ZH_EDITION_RE = re.compile(r"第\s*\d+\s*届")


def build_programme_catalog(
    candidates: list[Candidate],
    previous_payload: dict[str, Any] | None = None,
    *,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Merge current public editions into a durable programme catalogue."""
    today = as_of or current_date(date.today)
    programmes: dict[str, dict[str, Any]] = {}
    previous = previous_payload.get("programmes", []) if isinstance(previous_payload, dict) else []
    if isinstance(previous, list):
        for raw in previous:
            if not isinstance(raw, dict) or not str(raw.get("id", "")).strip():
                continue
            record = _clean_previous_programme(raw)
            for edition in record["editions"]:
                # Only the current public candidate pass can confirm an open call.
                # It replaces this provisional history entry in _merge_candidate.
                edition["deadline_status"] = catalogue_deadline_status(edition, as_of=today, retained=True)
            programmes[record["id"]] = record

    _repair_previous_programmes(programmes)

    for candidate in candidates:
        key = programme_identity(candidate)
        identity = edition_identity(candidate)
        matches = [record for record in programmes.values()
                   if (key.startswith("programme:") or record["id"].startswith("programme:")
                       or record["id"] == key)
                   and any(_same_edition(record, edition, candidate) for edition in record.get("editions", []))]
        explicit_matches = [record for record in matches if not record["id"].startswith("programme:")]
        if not candidate.programme_key and len(explicit_matches) == 1:
            key = explicit_matches[0]["id"]
        record = programmes.get(key)
        if record is None:
            record = _new_programme(candidate, key)
            programmes[key] = record
        # A matching edition proves that a URL-derived fallback catalogue is
        # the same programme. Carry its older editions with it, not just today.
        for matched in matches:
            if matched["id"] != key and matched["id"].startswith("programme:"):
                record["editions"].extend(matched["editions"])
                matched["editions"] = []
        # An organizer correction may change the fallback programme key.
        # Move the edition instead of retaining the old, incorrect copy too.
        for existing_key, existing in programmes.items():
            if existing_key != key:
                existing["editions"] = [edition for edition in existing.get("editions", [])
                                        if edition.get("id") != identity]
        _merge_candidate(record, candidate)

    result = []
    for record in programmes.values():
        editions = _dedupe_editions(record.get("editions", []))
        if not editions:
            continue
        for edition in editions:
            edition["deadline_status"] = catalogue_deadline_status(edition, as_of=today)
        editions.sort(key=_edition_sort_key, reverse=True)
        record["editions"] = editions
        record["edition_count"] = len(editions)
        record["latest_edition"] = editions[0] if editions else None
        record["topics"] = _unique([str(topic) for edition in editions for topic in edition.get("topics", [])])
        record["primary_topics"] = _unique([str(topic) for edition in editions
                                             for topic in edition.get("primary_topics", edition.get("topics", []))])
        result.append(record)
    result.sort(key=_programme_sort_key)
    return {
        "schema_version": PROGRAMME_CATALOG_SCHEMA_VERSION,
        "generated": today.isoformat(),
        "programmes": result,
    }


def catalogue_deadline_status(
    edition: dict[str, Any], *, as_of: date | None = None, retained: bool = False,
) -> str:
    """Never infer open applications from a future event or an old snapshot."""
    today = as_of or current_date(date.today)
    deadline = _catalogue_date(edition.get("deadline"))
    starts = [
        start for session in edition.get("sessions", [])
        if isinstance(session, dict) and (start := _catalogue_date(session.get("start_date")))
    ]
    # As for Candidate.status_reference_start, use the last selectable block.
    start = max(starts) if starts else _catalogue_date(edition.get("start_date") or edition.get("end_date"))
    status = str(edition.get("deadline_status"))
    if status == "closed" or (deadline and deadline < today) or (start and start <= today):
        return "closed"
    return "open" if status == "open" and not retained else "uncertain"


def _catalogue_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _same_edition(programme: dict, edition: dict, candidate: Candidate) -> bool:
    """Repair URL/identity migrations only with matching organizer, title and dates.

    A year alone is insufficient: separate sessions and similarly named schools
    must retain their identities. Unknown organizers cannot establish identity.
    """
    return _same_edition_records(programme, edition,
                                 {"id": programme_identity(candidate), "organizer": candidate.organizer},
                                 _edition_record(candidate))


def _same_clipped_title(old: dict, new: dict) -> bool:
    """Recognize the scanner's exact 140-character cut during ID migration.

    The application URL can serve several schools. Require the original
    source page, deadline and venue, in addition to the outer identity checks.
    """
    source = old.get("source_url")
    if (not source or source != new.get("source_url") or not old.get("deadline")
            or old["deadline"] != new.get("deadline")):
        return False
    short, full = sorted((str(e.get("title") or "") for e in (old, new)), key=len)
    if len(full) <= 140 or short != full[:137].rstrip() + "...":
        return False
    places = [re.split(r"\s*[,/]\s*", str(e.get("location") or "").strip().casefold()) for e in (old, new)]
    return bool(all(places[0])) and places[0] == places[1]


def _same_edition_records(programme: dict, edition: dict, current: dict, new_edition: dict) -> bool:
    organizer = " ".join(str(current.get("organizer", "")).casefold().split())
    if not organizer or organizer in {"unknown", "uncertain"}:
        return False
    if organizer != " ".join(str(programme.get("organizer", "")).casefold().split()):
        return False
    if not new_edition.get("start_date") or not new_edition.get("end_date"):
        return False
    prior_location = str(edition.get("location", "")).casefold().strip()
    current_location = str(new_edition.get("location", "")).casefold().strip()
    # Old snapshots sometimes stored the source's continent as the venue.
    # It is not conflicting venue evidence. Only an explicit/fallback identity
    # migration can use this exception, still requiring every other fact below.
    regions = {"europe", "asia", "africa", "north america", "south america", "oceania", "global"}
    explicit_migration = (
        str(current.get("id", "")).startswith("programme:") != str(programme.get("id", "")).startswith("programme:")
        or str(new_edition.get("id", "")).startswith("edition:") != str(edition.get("id", "")).startswith("edition:")
    )
    location_matches = prior_location == current_location or (
        explicit_migration and (prior_location in regions or current_location in regions)
    )
    if (edition.get("start_date") != new_edition["start_date"]
            or edition.get("end_date") != new_edition["end_date"]
            or edition.get("sessions", []) != new_edition.get("sessions", [])):
        return False
    title = _identity_title(str(new_edition.get("title", ""))).casefold()
    if title == _identity_title(str(edition.get("title", ""))).casefold():
        return location_matches
    return explicit_migration and _same_clipped_title(edition, new_edition)


def _repair_previous_programmes(programmes: dict[str, dict]) -> None:
    """Repair retained history even if its current source failed this scan."""
    explicit = [p for p in programmes.values() if not p["id"].startswith("programme:")]
    for fallback in [p for p in programmes.values() if p["id"].startswith("programme:")]:
        matches = [p for p in explicit if any(
            _same_edition_records(fallback, old, p, new)
            for old in fallback["editions"] for new in p["editions"]
        )]
        if len(matches) != 1:
            continue
        target = matches[0]
        for old in fallback["editions"]:
            matching = [new for new in target["editions"]
                        if _same_edition_records(fallback, old, target, new)]
            if len(matching) == 1:
                new = matching[0]
                aliases = {old["id"], *old.get("identity_aliases", []), *new.get("identity_aliases", [])}
                new["identity_aliases"] = sorted(aliases - {new["id"]})
            else:
                target["editions"].append(old)
        fallback["editions"] = []


def programme_identity(candidate: Candidate) -> str:
    explicit = candidate.programme_key.strip()
    if explicit:
        return explicit
    title = _identity_title(candidate.title).casefold()
    organizer = " ".join(candidate.organizer.casefold().split())
    stable = f"{organizer}|{title}"
    digest = hashlib.sha1(stable.encode("utf-8")).hexdigest()[:16]
    return f"programme:{digest}"


def edition_identity(candidate: Candidate) -> str:
    if candidate.identity_key.strip():
        return candidate.identity_key.strip()
    if isinstance(candidate, RepointedCandidate):
        return candidate.edition_id
    stable = "|".join(
        [
            candidate.source_url.strip(),
            candidate.title.strip(),
            candidate.start_date.isoformat() if candidate.start_date else "",
        ]
    )
    return "edition:" + hashlib.sha1(stable.encode("utf-8")).hexdigest()[:16]


def programme_path(programme: dict[str, Any]) -> str:
    return f"programmes/{programme['slug']}.html"


def programme_lookup(catalogue: dict[str, Any]) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for programme in catalogue.get("programmes", []):
        if not isinstance(programme, dict):
            continue
        for edition in programme.get("editions", []):
            if isinstance(edition, dict) and edition.get("id"):
                lookup[str(edition["id"])] = programme
                for alias in edition.get("identity_aliases", []):
                    lookup[str(alias)] = programme
    return lookup


def _identity_title(title: str) -> str:
    """Preserve the original key used for programme IDs, slugs and edition matching."""
    value = _EDITION_RE.sub("", _YEAR_RE.sub("", title))
    return _clean_title(value) or _clean_title(title)


def normalized_programme_title(title: str) -> str:
    """Remove edition markers while preserving parentheses around venue names."""
    value = _EDITION_RE.sub("", _YEAR_RE.sub("", title))
    value = re.sub(r"\(\s*,?\s*", "(", value)
    value = re.sub(r",?\s*\)", ")", value)
    value = re.sub(r"\s+([,:])", r"\1", value.replace("()", " "))
    return " ".join(value.strip(" -–—:|,").split()) or title.strip()


def _previous_title(raw: dict[str, Any], editions: list[dict[str, Any]]) -> str:
    title = str(raw.get("title", "")).strip()
    for edition in editions:
        original = str(edition.get("title") or "")
        if title and title == _identity_title(original):
            return normalized_programme_title(original)
    return title or "Research training programme"


def normalized_programme_title_zh(title: str) -> str:
    value = _ZH_YEAR_RE.sub("", title)
    value = _ZH_EDITION_RE.sub("", value)
    # Removing a year from “（2027）” or “（Qualia Structure，2027）” must
    # preserve the name without leaving an empty or dangling qualifier.
    value = re.sub(r"[,，、]\s*([)）])", r"\1", value)
    value = re.sub(r"([(（])\s*[,，、]\s*", r"\1", value)
    value = re.sub(r"[(（]\s*[)）]", "", value)
    return " ".join(value.strip(" -–—:|,，").split()) or _clean_title(title)


def _previous_title_zh(raw: dict[str, Any], editions: list[dict[str, Any]]) -> str:
    title = str(raw.get("title_zh") or "").strip()
    for edition in editions:
        original = str(edition.get("title_zh") or "")
        # Repair only a prior generated label, never a separately edited name.
        old_label = _clean_title(_ZH_EDITION_RE.sub("", re.sub(r"(?:19|20)\d{2}年?", "", original)))
        if title and old_label == title:
            return normalized_programme_title_zh(original)
    return title


def _new_programme(candidate: Candidate, key: str) -> dict[str, Any]:
    slug_base = slug(_identity_title(candidate.title))[:58] or "programme"
    title_zh = normalized_programme_title_zh(candidate.title_zh or candidate.title)
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]
    return {
        "id": key,
        "slug": f"{slug_base}-{digest}",
        "title": normalized_programme_title(candidate.title),
        "title_zh": title_zh,
        "organizer": candidate.organizer,
        "organizer_zh": candidate.organizer_zh,
        "summary": candidate.summary,
        "summary_zh": candidate.summary_zh,
        "topics": list(candidate.topic_keywords),
        "primary_topics": primary_topic_keywords(candidate),
        "editions": [],
    }


def _merge_candidate(record: dict[str, Any], candidate: Candidate) -> None:
    if candidate.organizer and candidate.organizer.lower() != "uncertain":
        record["organizer"] = candidate.organizer
    if candidate.organizer_zh:
        record["organizer_zh"] = candidate.organizer_zh
    if candidate.summary:
        record["summary"] = candidate.summary
    if candidate.summary_zh:
        record["summary_zh"] = candidate.summary_zh
    replacement = _edition_record(candidate)
    matching = [edition for edition in record.get("editions", [])
                if edition.get("id") == replacement["id"] or _same_edition(record, edition, candidate)]
    if candidate.title_zh and (matching or not record.get("title_zh")):
        record["title_zh"] = normalized_programme_title_zh(candidate.title_zh)
    aliases = [str(value) for edition in matching
               for value in [edition["id"], *edition.get("identity_aliases", [])]]
    explicit_editions = [edition for edition in matching if not str(edition["id"]).startswith("edition:")]
    if not candidate.identity_key and len({edition["id"] for edition in explicit_editions}) == 1:
        aliases.append(replacement["id"])
        replacement["id"] = explicit_editions[0]["id"]
    aliases = sorted(set(aliases) - {replacement["id"]})
    if aliases:
        replacement["identity_aliases"] = aliases
    record["editions"] = [edition for edition in record.get("editions", []) if edition not in matching]
    record["editions"].append(replacement)


def _edition_record(candidate: Candidate) -> dict[str, Any]:
    return {
        "id": edition_identity(candidate),
        "title": candidate.title,
        "title_zh": candidate.title_zh,
        "detail_path": candidate_detail_href(candidate),
        "official_url": safe_external_url(candidate.application_link) or safe_external_url(candidate.source_url),
        "source_url": safe_external_url(candidate.source_url),
        "application_url": safe_external_url(candidate.application_link),
        "location": public_location(candidate.location),
        "location_zh": candidate.location_zh,
        "start_date": _iso(candidate.start_date),
        "end_date": _iso(candidate.end_date),
        "deadline": _iso(candidate.deadline),
        "deadline_status": candidate.deadline_status,
        "duration_days": candidate.duration_days,
        **duration_bounds_fields(candidate),
        "mode": candidate.mode,
        "financial_summary": financial_summary_short(candidate),
        "financial_summary_zh": financial_summary_zh(candidate),
        "funding_available": candidate.funding_available,
        "fee_eur": candidate.fee_eur,
        "topics": list(candidate.topic_keywords),
        "primary_topics": primary_topic_keywords(candidate),
        "secondary_topics": list(candidate.secondary_topics),
        "summary": candidate.summary,
        "summary_zh": candidate.summary_zh,
        "sessions": [
            {
                "name": session.name,
                "start_date": session.start_date.isoformat(),
                "end_date": session.end_date.isoformat(),
                "application_deadline": _iso(session.application_deadline),
            }
            for session in candidate.sessions
        ],
    }


def _clean_previous_programme(raw: dict[str, Any]) -> dict[str, Any]:
    records = raw.get("editions", [])
    editions = [deepcopy(item) for item in records if isinstance(item, dict)] if isinstance(records, list) else []
    return {
        "id": str(raw.get("id", "")).strip(),
        "slug": str(raw.get("slug", "")).strip() or "programme",
        "title": _previous_title(raw, editions),
        "title_zh": _previous_title_zh(raw, editions),
        "organizer": str(raw.get("organizer", "")).strip(),
        "organizer_zh": str(raw.get("organizer_zh", "")).strip(),
        "summary": str(raw.get("summary", "")).strip(),
        "summary_zh": str(raw.get("summary_zh", "")).strip(),
        "topics": [str(item) for item in raw.get("topics", []) if str(item).strip()],
        "editions": editions,
    }


def _dedupe_editions(editions: list[Any]) -> list[dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for edition in editions:
        if not isinstance(edition, dict):
            continue
        identity = str(edition.get("id", "")).strip()
        if identity:
            records[identity] = edition
    return list(records.values())


def _edition_sort_key(edition: dict[str, Any]) -> tuple[str, str]:
    return (str(edition.get("start_date") or ""), str(edition.get("deadline") or ""))


def _programme_sort_key(programme: dict[str, Any]) -> tuple[int, str, str]:
    is_open = any(item.get("deadline_status") == "open" for item in programme.get("editions", []))
    return (0 if is_open else 1, str(programme.get("title", "")).casefold(), str(programme["id"]))


def _clean_title(value: str) -> str:
    return " ".join(value.replace("()", " ").strip(" -–—:|,()").split())


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result = []
    for value in values:
        normalized = value.strip()
        key = normalized.casefold()
        if normalized and key not in seen:
            seen.add(key)
            result.append(normalized)
    return result


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None
