"""Render saved edition evidence inside the current detail template."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from bs4 import BeautifulSoup, Tag

from .run_date import current_date
from .atomic_io import write_text_atomic
from .localization import mode_zh, topics_label_zh
from .programme_catalog import programme_path
from .site_assets import render_template
from .site_components import bilingual
from .site_detail import EVIDENCE_FIELDS, eligibility_reference
from .site_layout import footer_section, site_nav
from .site_localization import language_urls
from .site_programme import _edition_dates, _edition_deadline, _edition_status
from .site_seo import OG_IMAGE, SITE_URL, event_metadata, seo_description, seo_head
from .urls import safe_external_url
from .utils import topics_label


_LEGACY_SITE_URL = "https://lione12138.github.io/summer-school-radar/"


def _pair(tag: Tag | None, fallback: tuple[str, str] = ("", "")) -> tuple[str, str]:
    if not tag:
        return fallback
    english, chinese = tag.select_one(".lang-en"), tag.select_one(".lang-zh")
    if not english and not chinese:
        text = tag.get_text(" ", strip=True)
        return (text, text) if text else fallback
    en = english.get_text(" ", strip=True) if english else fallback[0]
    zh = chinese.get_text(" ", strip=True) if chinese else fallback[1]
    return en, zh or en


def _url(tag: Tag | None, key: str = "href") -> str:
    return safe_external_url(str(tag.get(key) or "")) if tag else ""


def _editorial_panels(doc: BeautifulSoup) -> dict[str, dict]:
    """Retain all paragraphs and the citation on an archived edition."""
    panels = {}
    for section_id, key in (("overview", "overview"), ("eligibility", "audience")):
        panel = doc.select_one(f"#{section_id}")
        if panel and (url := _url(panel.select_one('a[data-i18n="detail.content.source"]'))):
            paragraphs = [_pair(p) for p in panel.select("p") if p.get_text(strip=True)]
            if paragraphs:
                panels[key] = {"source_url": url, "paragraphs": paragraphs}
    return panels


def _evidence(doc: BeautifulSoup) -> list[dict[str, str]]:
    items = []
    # Reconstruct named fragments from the original field, never its old position.
    keys = {label: key for key, label, _ in EVIDENCE_FIELDS}
    assigned = set()
    for item in doc.select(".evidence-item"):
        heading, quote_tag = item.select_one("summary"), item.select_one("blockquote")
        if not quote_tag or not quote_tag.get_text(strip=True):
            continue
        label = str(heading.get("data-i18n")) if heading else ""
        items.append({
            "key": keys.get(label, "") if label not in assigned else "",
            "label": label if label in keys else "detail.source",
            "title": heading.get_text(strip=True) if heading else "Official source",
            "text": quote_tag.get_text().strip(),
            "url": _url(item.select_one("a")) or _url(quote_tag, "cite"),
        })
        assigned.add(label)
    # The earliest editions stored original quotations in bilingual paragraphs.
    for paragraph in doc.select('h2[data-i18n="detail.source"] ~ p:not([data-i18n])'):
        text, _ = _pair(paragraph)
        if text:
            items.append({"key": "", "label": "detail.source", "title": "Official source", "text": text, "url": ""})
    return items


def _sections(doc: BeautifulSoup, official: str) -> list[dict[str, Any]]:
    sections = []
    for section in doc.select(".programme-content"):
        en, zh = _pair(section.select_one("h2"))
        paragraphs = [_pair(p) for p in section.select("p")]
        link = _url(section.select_one("a.source-link")) or official
        if en and paragraphs:
            sections.append(dict(heading=en, heading_zh=zh, paragraphs=paragraphs, source_url=link))
    return sections


def _programme_source(doc: BeautifulSoup, edition: dict[str, Any]) -> str:
    if source := safe_external_url(edition.get("source_url")):
        return source
    previous = _url(doc.select_one('a[data-i18n="action.official.programme"]'))
    if previous and previous != safe_external_url(edition.get("application_url")):
        return previous
    # Early catalogues had only one official link. Newer official_url often
    # points directly to the application form, which may already be retired.
    if "source_url" not in edition and "application_url" not in edition:
        return safe_external_url(edition.get("official_url"))
    return ""


def _retire_application_metadata(event: dict[str, Any]) -> None:
    # Previous releases defaulted every event to scheduled and every non-hybrid
    # event to offline. Neither can be inferred from old application data.
    for key in ("offers", "potentialAction", "eventAttendanceMode", "sameAs"):
        event.pop(key, None)
    if event.get("eventStatus") == "https://schema.org/EventScheduled":
        event.pop("eventStatus")
    children = event.get("subEvent", [])
    for child in children if isinstance(children, list) else [children]:
        if isinstance(child, dict):
            _retire_application_metadata(child)


def _event(doc: BeautifulSoup, relative: str, source: str, mode: str) -> str:
    script = doc.select_one('script[type="application/ld+json"]')
    if not script or mode == "online":
        return ""
    try:
        event = json.loads(script.get_text())
    except ValueError:
        return ""
    if not isinstance(event, dict) or event.get("@type") not in {"Event", "EducationEvent"}:
        return ""
    _retire_application_metadata(event)
    event.update(event_metadata(relative, source, mode))
    if isinstance(event.get("image"), list):
        event["image"] = [OG_IMAGE if url == _LEGACY_SITE_URL + "og-image.png" else url for url in event["image"]]
    payload = json.dumps(event, ensure_ascii=False).replace("<", "\\u003c")
    return render_template("components/jsonld.html", payload=payload)


def _schedule(doc: BeautifulSoup) -> str:
    schedule = doc.select_one(".session-list")
    if not schedule:
        return ""
    sessions = [dict(zip(("en", "zh"), _pair(row))) for row in schedule.select("li")]
    title, title_zh = _pair(schedule.select_one("summary"))
    return render_template("components/session_details.html", en=title, zh=title_zh, sessions=sessions)


def refresh_archive_detail(
    target: Path, edition: dict[str, Any], programme: dict[str, Any], site_config: dict[str, Any] | None = None,
) -> bool:
    """Read structured text, never carry forward an old page shell, script or CTA."""
    doc = BeautifulSoup(target.read_text(encoding="utf-8"), "html.parser")
    if not doc.select_one(".detail-header .status-badge"):
        return False
    relative = quote(unquote(edition["detail_path"]), safe="/")
    title = edition.get("title") or programme["title"]
    title_zh = edition.get("title_zh") or programme.get("title_zh") or title
    location = edition.get("location") or "Location uncertain"
    location_zh = edition.get("location_zh") or edition.get("location") or "地点待确认"
    topics = edition.get("topics") or []
    mode = edition.get("mode") or ""
    source = _programme_source(doc, edition)
    status_key, en, zh = _edition_status(edition)
    unconfirmed = status_key in {"programme.uncertain", "programme.open"}
    if unconfirmed:
        en, zh = "Application status unconfirmed", "申请状态待核实"
    summary = _pair(doc.select_one('[data-i18n="detail.overview"] + p'),
                    (edition.get("summary") or title, edition.get("summary_zh") or title_zh))
    eligibility = _pair(doc.select_one('[data-i18n="detail.eligibility"] + p'),
                        ("Eligibility was not recorded for this edition.", "本届没有已核实的资格说明。"))
    deadline = _edition_deadline(edition, label=False)
    deadline_iso = edition.get("deadline") if deadline[0] else ""
    if not deadline_iso:
        deadline = _pair(doc.select_one(".deadline-value"), ("Deadline uncertain", "截止日期待确认"))
    updated = current_date(date.today).isoformat()
    duration = doc.select_one(".attendance-dates") or doc.select_one(".detail-facts > span:first-child:not(.status-badge)")
    dates = _pair(duration, _edition_dates(edition))
    if len(edition.get("sessions") or []) > 1 and not duration:
        dates = _pair(doc.select_one(".session-list summary"), ("Selectable sessions", "可选时段"))
    html = render_template(
        "detail.html", archived=True, unconfirmed=unconfirmed, title=title, title_zh=title_zh,
        archive_description_zh=seo_description(f"{zh}。{title_zh} · {dates[1]} · {location_zh}"),
        seo_head=seo_head(SITE_URL + relative, seo_description(f"{en}. {title} · {dates[0]} · {location}"),
                          site_config or {}, title=title, asset_prefix="../", og_type="article",
                          alternates=language_urls(relative), indexable=not unconfirmed),
        jsonld=_event(doc, relative, source, mode), nav=site_nav(home="../index.html", root="../"),
        programme_href="../" + programme_path(programme), status_class="found", status=bilingual(en, zh),
        bilingual_title=bilingual(title, title_zh),
        organization=bilingual(f"{programme['organizer']} · {location}",
                               f"{programme.get('organizer_zh') or programme['organizer']} · {location_zh}"),
        duration=bilingual(*dates), mode=bilingual(mode or "Mode uncertain", mode_zh(mode)),
        status_as_of=updated, deadline=bilingual(*deadline), deadline_iso=deadline_iso,
        has_session_deadlines=any(s.get("application_deadline") for s in edition.get("sessions") or [] if isinstance(s, dict)),
        summary=bilingual(*summary), eligibility=bilingual(*eligibility),
        eligibility_source=eligibility_reference(source, _url(doc.select_one("#eligibility a.eligibility-source"))),
        evidence_items=_evidence(doc), detail_sections=_sections(doc, source), source_url=source,
        editorial_panels=_editorial_panels(doc),
        financial_summary=bilingual(*_pair(doc.select_one(".decision-value"), (
            edition.get("financial_summary") or "Fee not stated", edition.get("financial_summary_zh") or ""))),
        session_schedule=_schedule(doc), location=bilingual(location, location_zh),
        topics=bilingual(topics_label(topics) or "Research training", topics_label_zh(topics) or "科研训练"),
        footer=footer_section(updated, root="../"),
    )
    write_text_atomic(target, html)
    return True
