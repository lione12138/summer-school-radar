"""Refresh previously indexed editions without reintroducing them as current calls."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .models import Candidate
from .programme_catalog import programme_path
from .site_archive_detail import refresh_archive_detail
from .site_assets import render_template
from .site_components import bilingual
from .site_paths import candidate_detail_href
from .site_programme import _edition_dates, _edition_status
from .site_withdrawal import write_withdrawn_page
from .urls import safe_external_url
from .utils import DISPLAY_MIN_DURATION_DAYS


def archive_display_copy(candidate: Candidate) -> Candidate:
    """Keep old timetable and capacity fragments out of the archive's decision fields."""
    changes = {}
    if re.fullmatch(r"\s*\d{1,2}:\d{2}\s*[-–—]\s*\d{1,2}:\d{2}\s*", candidate.location or ""):
        changes["location"] = "Location uncertain"
        if not candidate.location_zh or candidate.location_zh.strip() == candidate.location.strip():
            changes["location_zh"] = "地点待确认"
    if candidate.fee_eur is None and re.fullmatch(
        r"\s*(?:the (?:course|school) is )?limited to \d+ (?:participants|students|places)\.?\s*",
        candidate.fee or "", re.I,
    ):
        changes["fee"] = ""
    return replace(candidate, **changes) if changes else candidate


def refresh_retained_editions(
    output_dir: Path, programmes: list[dict[str, Any]], current: list[Candidate],
    site_config: dict[str, Any] | None = None,
) -> list[str]:
    """Keep original detail evidence, but retire stale recommendations and calendars.

    The deployment seeds the previous bilingual detail pages plus programmes.json.
    Localized pages are regenerated from the refreshed originals afterwards.
    """
    active = {unquote(candidate_detail_href(candidate)) for candidate in current}
    rendered = active.copy()
    rows = []
    for programme in programmes:
        for edition in programme["editions"]:
            href = str(edition.get("detail_path") or "")
            path = unquote(href)
            if path in rendered or not re.fullmatch(r"opportunities/[\w-]+\.html", path):
                continue
            target = output_dir / path
            if not target.is_file() or not target.resolve().is_relative_to(output_dir.resolve()):
                continue
            if not refresh_archive_detail(target, edition, programme, site_config):
                continue
            rendered.add(path)
            if (
                edition["deadline_status"] == "closed"
                and edition.get("mode") in {"in-person", "hybrid"}
                and edition.get("start_date")
                and (edition.get("duration_days") or 0) >= DISPLAY_MIN_DURATION_DAYS
                and (edition.get("funding_available") is True or edition.get("fee_eur") is not None)
                and safe_external_url(edition.get("official_url"))
            ):
                rows.append(_retained_archive_row(programme, edition))
    # Old aliases and already withdrawn URLs are not necessarily in today's
    # withdrawal manifest. Give them the current notice, never a stale CTA.
    for target in (output_dir / "opportunities").glob("*.html"):
        path = target.relative_to(output_dir).as_posix()
        if path not in rendered:
            write_withdrawn_page(output_dir, path, only_existing=True)
    return rows


def _retained_archive_row(programme: dict[str, Any], edition: dict[str, Any]) -> str:
    status_key, status_en, _ = _edition_status(edition)
    session_count = len(edition.get("sessions", []))
    dates = _edition_dates(edition)
    if session_count > 1:
        dates = (f"{session_count} selectable sessions", f"{session_count} 个可选时段")
    search = " ".join([
        *(str(edition.get(key) or "") for key in ("title", "title_zh", "location", "location_zh", "start_date")),
        programme["organizer"], programme["organizer_zh"], *edition.get("topics", []),
    ]).lower()
    return render_template(
        "home/archive_row.html",
        year=str(edition.get("start_date") or "")[:4],
        status_key=status_key,
        status_en=status_en,
        title=bilingual(edition.get("title") or programme["title"], edition.get("title_zh") or ""),
        organizer=bilingual(programme["organizer"], programme["organizer_zh"]),
        location=bilingual(edition.get("location") or "", edition.get("location_zh") or ""),
        duration=bilingual(*dates),
        funding=bilingual(edition.get("financial_summary") or "", edition.get("financial_summary_zh") or ""),
        search=search,
        detail_href=edition["detail_path"],
        programme_href=programme_path(programme),
        official_url=safe_external_url(edition.get("official_url")),
    )
