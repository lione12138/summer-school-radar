"""Localized search metadata for individual editions and recurring programmes."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any, TypeVar

from .financial_normalization import financial_terms, registration_only_free
from .localization import date_zh, financial_summary_zh
from .models import Candidate
from .programme_sessions import programme_duration_label, programme_duration_label_zh
from .site_components import financial_summary_short, public_location, public_location_zh
from .site_localization import LANGUAGES

Record = TypeVar("Record", Candidate, dict[str, Any])
Metadata = tuple[str, str]
_CALL_PREFIX = re.compile(r"^(?:call for applications|申请征集)\s*[:：]\s*", re.I)


def _name(value: str) -> str:
    """A retained announcement headline is not a current invitation to apply."""
    original = " ".join(value.split())
    return _CALL_PREFIX.sub("", original).strip() or original


def _organizer(record: Candidate | dict[str, Any], language: str) -> str:
    if isinstance(record, Candidate):
        en, zh = record.organizer, record.organizer_zh
    else:
        en, zh = record.get("organizer"), record.get("organizer_zh")
    name = str((zh if language == "zh" else "") or en or "").strip()
    return "" if name.casefold() in {"unknown", "uncertain", "待确认"} else name


def distinguish_titles(
    records: Sequence[Record], build: Callable[[Record, str], Metadata],
) -> Callable[[Record, str], Metadata]:
    """Only disambiguate collisions in the language where they occur."""
    snippets = {(id(item), lang): build(item, lang) for item in records for lang in LANGUAGES}
    counts = Counter((lang, title.casefold()) for (_, lang), (title, _) in snippets.items())

    def localized(item: Record, language: str) -> Metadata:
        title, description = snippets[id(item), language]
        if counts[language, title.casefold()] > 1:
            host = _organizer(item, language)
            if host and host.casefold() not in title.casefold():
                title = f"{title.removesuffix(' | Summa')} · {host} | Summa"
        return title, description

    return localized


def _schedule(item: Candidate, zh: bool) -> str:
    if item.sessions or item.flexible_research_dates:
        return programme_duration_label_zh(item) if zh else programme_duration_label(item)
    start, end = item.start_date, item.end_date
    if not start:
        return ""
    if not end or end <= start:
        return f"{date_zh(start)}开始" if zh else f"Starts {start.isoformat()}"
    if zh:
        return f"{date_zh(start)}至{date_zh(end)}"
    return f"{start.isoformat()} to {end.isoformat()}"


def _finance(item: Candidate, zh: bool) -> str:
    terms = financial_terms(item)
    if terms.support_status == "conditional":
        return "资助有条件，不保证获得" if zh else "Funding is conditional, not guaranteed"
    if registration_only_free(item):
        return "注册免费，食宿和差旅支持未说明" if zh else "Free registration. Travel, meals and lodging support unspecified"
    if terms.support_status == "offered":
        return "提供资助，具体范围见项目说明" if zh else "Funding offered"
    if terms.fee_status != "stated" or item.funding_available is True or terms.support_status == "conflicting":
        return ""
    summary = financial_summary_zh(item) if zh else financial_summary_short(item)
    if summary in {"费用 EUR 0", "Fee EUR 0"}:
        return "免项目费，其他开支请另行核实" if zh else "No participation fee. Check other costs separately"
    return summary


def candidate_metadata(item: Candidate, language: str) -> Metadata:
    zh = language == "zh"
    name = _name((item.title_zh if zh else "") or item.title)
    title = name
    if item.start_date and not re.search(r"(?<!\d)20\d\d(?!\d)", name):
        year = item.start_date.year
        title = f"{year}年 {name}" if zh else f"{name} {year}"

    location = public_location(item.location)
    if zh and location:
        location = item.location_zh.strip() or public_location_zh(location)
    deadline = ""
    if item.deadline_status == "closed":
        deadline = "申请已截止" if zh else "Applications closed"
    elif any(session.application_deadline for session in item.sessions):
        deadline = "各时段申请截止日期见详情" if zh else "See individual session deadlines"
    elif item.deadline:
        deadline = f"申请截止 {date_zh(item.deadline)}" if zh else f"Application deadline {item.deadline.isoformat()}"

    # Keep dates and financial qualifications intact even with a long official title.
    facts = [_schedule(item, zh), deadline]
    description = " · ".join(filter(None, facts))
    finance = _finance(item, zh).strip().rstrip("。.")
    with_finance = " · ".join(filter(None, [description, finance]))
    if len(with_finance) <= 160:
        description = with_finance
    for extra in (location, name):
        extended = " · ".join(filter(None, [extra, description]))
        if len(extended) <= 160:
            description = extended
    return f"{title} | Summa", description or name


def programme_metadata(programme: dict[str, Any], language: str) -> Metadata:
    zh = language == "zh"
    name = (programme.get("title_zh") if zh else "") or programme.get("title")
    name = _name(name or ("科研训练项目" if zh else "Research training programme"))
    host = _organizer(programme, language)
    years = set()
    for edition in programme.get("editions", []):
        try:
            years.add(str(date.fromisoformat(str(edition.get("start_date"))).year))
        except ValueError:
            continue
    if zh:
        label = "项目档案"
        history = "、".join(sorted(years)) + "年项目记录" if years else "项目记录"
        details = "查看项目日期、申请信息和官方链接"
    else:
        label = "Programme history"
        history = "Programme records" + (" for " + ", ".join(sorted(years)) if years else "")
        details = "View dates, application details and official links"
    parts = [name, history]
    if host and len(" · ".join(parts)) > 160 and len(host) < len(name):
        parts[0] = host
    elif host and host.casefold() not in name.casefold() and len(" · ".join([name, host, history])) <= 160:
        parts.insert(1, host)
    if len(" · ".join([*parts, details])) <= 160:
        parts.append(details)
    return f"{name} — {label} | Summa", " · ".join(parts)
