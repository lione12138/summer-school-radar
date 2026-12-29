from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from .run_date import current_date
from .detail_content import has_navigation
from .localization import topics_label_zh
from .programme_catalog import catalogue_deadline_status
from .site_assets import render_template
from .site_components import bilingual
from .site_layout import footer_section, site_nav
from .site_localization import language_urls
from .site_seo import OG_IMAGE, SITE_URL, seo_description, seo_head
from .urls import safe_external_url
from .utils import topics_label


def render_programme_page(programme: dict[str, Any], site_config: dict[str, Any]) -> str:
    path = f"programmes/{programme['slug']}.html"
    title = str(programme.get("title") or "Research training programme")
    title_zh = str(programme.get("title_zh") or title)
    organizer = str(programme.get("organizer") or "Organizer not stated")
    organizer_zh = str(programme.get("organizer_zh") or organizer)
    topics = [str(value) for value in programme.get("topics", [])]
    topic_en = topics_label(topics) or "Research training"
    topic_zh = topics_label_zh(topics) or "科研训练"
    editions = [item for item in programme.get("editions", []) if isinstance(item, dict)]
    # The catalogue is newest first. A future edition awaiting verification
    # should never bury an older edition that is still accepting applications.
    editions.sort(key=edition_order)
    summary = _programme_summary(programme, editions)
    description = seo_description(
        f"{title}: dates, application status, funding and fees across {len(editions)} verified edition"
        f"{'s' if len(editions) != 1 else ''}, linked to official sources."
    )
    canonical = SITE_URL + path
    updated = current_date(date.today).isoformat()
    return render_template(
        "programme.html",
        title=title,
        title_zh=title_zh,
        seo_head=seo_head(
            canonical,
            description,
            site_config,
            title=f"{title} — Editions, Funding & Deadlines | Summa",
            asset_prefix="../",
            og_type="article",
            image_alt=f"{title} programme history on Summa",
            alternates=language_urls(path),
            indexable=any(catalogue_deadline_status(edition) in {"open", "closed"} for edition in editions),
        ),
        jsonld=_programme_jsonld({**programme, "editions": editions}, path),
        nav=site_nav(home="../index.html", root="../"),
        bilingual_title=bilingual(title, title_zh),
        organizer=bilingual(organizer, organizer_zh),
        summary=summary,
        topics=bilingual(topic_en, topic_zh),
        edition_count=bilingual(
            f"{len(editions)} verified edition{'s' if len(editions) != 1 else ''}",
            f"已核实 {len(editions)} 届",
        ),
        pattern=render_template("programme/pattern.html", **_programme_pattern(editions)) if len(editions) > 1 else "",
        edition_cards="".join(_edition_card(edition, show_title=len(editions) > 1) for edition in editions),
        footer=footer_section(updated, root="../"),
    )


def edition_order(edition: dict[str, Any]) -> tuple[int, date]:
    status = catalogue_deadline_status(edition)
    return (
        {"open": 0, "uncertain": 1, "closed": 2}[status],
        (_parse_date(edition.get("deadline")) or date.max) if status == "open" else date.max,
    )


def _programme_summary(programme: dict[str, Any], editions: list[dict[str, Any]]) -> str:
    """Omit title echoes and navigation fragments from older catalogue captures."""
    en = str(programme.get("summary") or "").strip()
    zh = str(programme.get("summary_zh") or "").strip()
    titles = {str(row.get(field) or "").strip() for row in [programme, *editions] for field in ("title", "title_zh")}
    for text in (en, zh):
        if text and (text in titles or has_navigation(text) or re.search(
            r"^(?:home|主页)\s*[-|]|(?:overview|概览)\s*·.*\(indico\)|\bwelcome-courses-"
            r"|does not support javascript|浏览器不支持|主页\s+目录\s+搜索",
            text, re.I,
        )):
            return ""
    return bilingual(en, zh) if en else ""


def _programme_pattern(editions: list[dict[str, Any]]) -> dict[str, str]:
    starts = [value for edition in editions if (value := _parse_date(edition.get("start_date")))]
    deadlines = [value for edition in editions if (value := _parse_date(edition.get("deadline")))]
    durations = sorted(
        int(value)
        for edition in editions
        for value in (edition.get("duration_days"), edition.get("duration_max_days"))
        if value is not None and int(value) > 0
    )
    locations = _unique(str(edition.get("location") or "") for edition in editions)
    locations_zh = _unique(str(edition.get("location_zh") or "") for edition in editions)
    finances = _unique(str(edition.get("financial_summary") or "") for edition in editions)
    finances_zh = _unique(str(edition.get("financial_summary_zh") or "") for edition in editions)
    years = ", ".join(str(year) for year in sorted({value.year for value in starts})) or "Not stated"
    month_numbers = sorted({value.month for value in deadlines})
    months_en = ", ".join(date(2000, month, 1).strftime("%B") for month in month_numbers) or "Not stated"
    months_zh = "、".join(f"{month}月" for month in month_numbers) or "未说明"
    if durations:
        duration_en = f"{durations[0]} days" if durations[0] == durations[-1] else f"{durations[0]}–{durations[-1]} days"
        duration_zh = f"{durations[0]} 天" if durations[0] == durations[-1] else f"{durations[0]}–{durations[-1]} 天"
    else:
        duration_en, duration_zh = "Not stated", "未说明"
    return {
        "basis": bilingual(
            f"Based on {len(editions)} verified editions. These are past observations and no future call is inferred.",
            f"仅汇总已核实的 {len(editions)} 届记录，无法据此推断下一届招生安排。",
        ),
        "years": bilingual(years, years),
        "duration": bilingual(duration_en, duration_zh),
        "months": bilingual(months_en, months_zh),
        "venues": bilingual(", ".join(locations) or "Not stated", "、".join(locations_zh) or "未说明"),
        "finances": bilingual(" · ".join(finances[:4]) or "Not stated", " · ".join(finances_zh[:4]) or "未说明"),
    }


def _unique(values) -> list[str]:
    return list(dict.fromkeys(value.strip() for value in values if value.strip()))


def edition_fields(edition: dict[str, Any]) -> dict[str, str]:
    """Use the same dates, fee and venue from one specific edition on both indexes."""
    count = len(edition.get("sessions") or [])
    dates_en, dates_zh = _edition_dates(edition)
    if count > 1:
        dates_en = f"{count} programme sessions · Overall window {dates_en}"
        dates_zh = f"{count} 个可选时段 · 总体日期范围 {dates_zh}"
    deadline_en, deadline_zh = _edition_deadline(edition)
    location = str(edition.get("location") or "")
    funding = str(edition.get("financial_summary") or "")
    detail_path = str(edition.get("detail_path") or "")
    return {
        "dates": bilingual(dates_en, dates_zh),
        "deadline": bilingual(deadline_en, deadline_zh) if deadline_en else "",
        "location": bilingual(location or "Location not stated", str(edition.get("location_zh") or location or "地点未说明")),
        "funding": bilingual(
            funding or "Funding or fee not stated",
            str(edition.get("financial_summary_zh") or funding or "资助或费用未说明"),
        ),
        "detail_href": f"../{detail_path}" if detail_path else "",
    }


def _edition_card(edition: dict[str, Any], *, show_title: bool) -> str:
    status_key, status_en, status_zh = _edition_status(edition)
    start = _parse_date(edition.get("start_date"))
    return render_template(
        "programme/edition_card.html",
        status_key=status_key,
        status=bilingual(status_en, status_zh),
        state=catalogue_deadline_status(edition),
        year=start.year if start else None,
        title=bilingual(str(edition.get("title") or "Edition"), str(edition.get("title_zh") or "")) if show_title else "",
        official_url=safe_external_url(edition.get("official_url")),
        **edition_fields(edition),
    )


def _edition_status(edition: dict[str, Any]) -> tuple[str, str, str]:
    status = catalogue_deadline_status(edition)
    if status == "open":
        return "programme.open", "Applications open", "申请开放"
    if status == "uncertain":
        return "programme.uncertain", "Application status unconfirmed", "申请状态待核实"
    start = _parse_date(edition.get("start_date"))
    end = _parse_date(edition.get("end_date")) or start
    today = current_date(date.today)
    if start and start > today:
        return "library.upcoming_closed", "Upcoming · applications closed", "即将举办 · 申请已结束"
    if start and start <= today and (end is None or end >= today):
        return "library.ongoing_closed", "Ongoing · applications closed", "正在举办 · 申请已结束"
    return "library.past_closed", "Past edition · applications closed", "往届项目 · 申请已结束"


def _edition_dates(edition: dict[str, Any]) -> tuple[str, str]:
    start = _parse_date(edition.get("start_date"))
    end = _parse_date(edition.get("end_date"))
    if not start:
        return "Dates not stated", "日期未说明"
    english = start.strftime("%d %b %Y")
    chinese = f"{start.year}年{start.month}月{start.day}日"
    if end and end != start:
        english += f" – {end.strftime('%d %b %Y')}"
        chinese += f"—{end.year}年{end.month}月{end.day}日"
    return english, chinese


def _edition_deadline(edition: dict[str, Any], *, label: bool = True) -> tuple[str, str]:
    deadline = _parse_date(edition.get("deadline"))
    if deadline is None:
        return "", ""
    en = deadline.strftime("%d %b %Y")
    zh = f"{deadline.year}年{deadline.month}月{deadline.day}日"
    return (f"Application deadline: {en}", f"申请截止：{zh}") if label else (en, zh)


def _programme_jsonld(programme: dict[str, Any], path: str) -> str:
    items = []
    for index, edition in enumerate(programme.get("editions", []), start=1):
        detail_path = str(edition.get("detail_path") or "")
        if not detail_path:
            continue
        items.append(
            {
                "@type": "ListItem",
                "position": index,
                "name": str(edition.get("title") or "Programme edition"),
                "url": SITE_URL + "en/" + detail_path,
            }
        )
    payload = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": str(programme.get("title") or "Research training programme"),
        "url": SITE_URL + "en/" + path,
        "description": str(programme.get("summary") or "Verified programme editions on Summa."),
        "image": OG_IMAGE,
        "mainEntity": {
            "@type": "ItemList",
            "numberOfItems": len(items),
            "itemListElement": items,
        },
    }
    encoded = json.dumps(payload, ensure_ascii=False, indent=2)
    encoded = encoded.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return render_template("components/jsonld.html", payload=encoded)


def _parse_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None
