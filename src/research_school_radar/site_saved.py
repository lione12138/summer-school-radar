"""Static shell for browser-local saved editions, searches and deadline reminders."""
from __future__ import annotations

from datetime import date
import json
from pathlib import Path

from .atomic_io import write_text_atomic
from .audience_facets import LEVELS
from .localization import TOPIC_ZH
from .run_date import current_date
from .site_assets import render_template
from .site_filters import ACCESS_LABELS, CONDITION_LABELS, INTERNATIONAL_ROUTES, SUPPORT_LABELS
from .site_layout import footer_section, site_nav
from .site_localization import language_urls, read_i18n_contract, write_localized_page
from .site_seo import SITE_URL, seo_head
from .venue_facets import COUNTRIES


_SAVED_METADATA = {
    "en": (
        "Saved opportunities and application calendar · Summa",
        "Compare saved programmes, follow searches and add application deadlines to your calendar.",
    ),
    "zh": (
        "我的收藏与申请日历 · Summa",
        "比较收藏的科研项目，追踪订阅条件下的新项目，并将申请截止日添加到日历。",
    ),
}


def _filter_labels(i18n: dict) -> str:
    """Keep labels available even when a saved filter temporarily has no matches."""
    labels = {
        "country": {en: (en, zh) for en, zh in COUNTRIES.items()},
        "topic": {en.lower(): (en, zh) for en, zh in TOPIC_ZH.items()},
        "level": LEVELS,
        "benefit": SUPPORT_LABELS,
        "access": ACCESS_LABELS,
        "condition": CONDITION_LABELS,
        "kind": {
            "research-school": ("Research schools and courses", "科研学校与短期课程"),
            "summer-research": ("Summer research programmes", "暑期科研项目"),
        },
        "funding": {
            tier: (i18n[key]["en"], i18n[key]["zh"])
            for tier in ("funded", "competitive", "self-funded", "low-fee", "unresolved")
            if (key := "dir." + tier) in i18n
        },
        "fresh": {"true": ("Today", "今日")},
    }
    return json.dumps(labels, ensure_ascii=False, separators=(",", ":"))


def write_saved_pages(output_dir: Path, *, i18n_source: str) -> None:
    """Only public metadata is rendered at build time. No analytics belong on the planner."""
    path = "saved.html"
    title, description = _SAVED_METADATA["en"]
    i18n = read_i18n_contract(i18n_source)
    html = render_template(
        "saved.html",
        title=title,
        title_zh=_SAVED_METADATA["zh"][0],
        filter_labels=_filter_labels(i18n), international_routes=INTERNATIONAL_ROUTES,
        seo_head=seo_head(
            SITE_URL + path, description, {}, title=title,
            alternates=language_urls(path), indexable=False,
        ),
        nav=site_nav(home="index.html"),
        footer=footer_section(current_date(date.today).isoformat()),
    )
    write_text_atomic(output_dir / path, html)
    for language, (title, description) in _SAVED_METADATA.items():
        write_localized_page(
            output_dir, html, language=language, filesystem_path=path, page_path=path,
            i18n=i18n, title=title, description=description,
        )
