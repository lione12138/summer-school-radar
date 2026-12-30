from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .run_date import current_date
from .localization import financial_summary_zh, topics_label_zh
from .financial_normalization import financial_terms
from .models import Candidate
from .curated import reviewed_candidates
from .programme_catalog import edition_identity
from .publication import (
    is_archive_candidate,
    is_upcoming_candidate,
    public_tier,
)
from .site_assets import render_template
from .site_components import (
    bilingual as _bilingual,
    candidate_deadline_cell as _candidate_deadline_cell,
    duration_cell as _duration_cell,
    financial_summary_short as _financial_summary_short,
    public_location as _public_location,
    public_location_zh as _public_location_zh,
)
from .application_brief import CHECK_KEYS, ApplicationChecklist, application_checklist
from .application_support import SUPPORT_ROWS
from .application_conditions import ApplicationConditions, application_conditions
from .site_filters import candidate_topics, filter_values, render_filters, render_pagination
from .site_freshness import site_freshness
from .site_home import (
    about_section as _about_section,
    faq_section as _faq_section,
    how_it_works_section as _how_it_works_section,
)
from .site_layout import footer_section as _footer_section, site_nav as _site_nav
from .site_localization import language_urls
from .site_paths import candidate_detail_href
from .site_seo import (
    SITE_DESCRIPTION as _SITE_DESCRIPTION,
    SITE_TITLE as _SITE_TITLE,
    SITE_URL as _SITE_URL,
    jsonld_block,
    seo_head,
)
from .urls import safe_external_url
from .utils import topics_label
from .venue_facets import COUNTRIES


def _collection_note_zh(note: str) -> str:
    name, separator, detail = note.partition(":")
    if not separator:
        return ""
    lowered = detail.lower()
    if "access was blocked" in lowered:
        return f"{name}：该来源网站阻止了本次自动访问。"
    if "browser rendering unavailable" in lowered:
        return f"{name}：当前无法使用浏览器渲染，请暂时直接查看官网。"
    if "high-quality official source; check manually" in lowered:
        return f"{name}：高质量官方来源，目前无法稳定自动采集，请直接查看官网。"
    return ""


def _status_banner(opportunity_count: int, tracked_sources: int) -> str:
    noun = "opportunity" if opportunity_count == 1 else "opportunities"
    return render_template(
        "home/status_banner.html",
        variant="" if opportunity_count else "info",
        message_en=f"Browse {opportunity_count} {noun}. Summa tracks {tracked_sources} trusted sources.",
        message_zh=f"当前目录共 {opportunity_count} 条，Summa 跟踪 {tracked_sources} 个可信来源。",
    )


def _subscribe_action(site_config: dict[str, Any]) -> str:
    """Return a safe email-subscription endpoint when configured.

    Powered by an RSS-to-email service watching feed.xml, so no backend is
    needed on the static site."""
    config = site_config.get("subscribe", {})
    if not isinstance(config, dict):
        return ""
    provider = str(config.get("provider", "none")).lower()
    if provider == "buttondown":
        username = str(config.get("buttondown_username", "")).strip()
        if not username:
            return ""
        action = safe_external_url(f"https://buttondown.email/api/emails/embed-subscribe/{quote(username, safe='')}")
        if not action:
            return ""
        return action
    if provider == "followit":
        action = safe_external_url(config.get("followit_form_action"))
        if not action:
            return ""
        return action
    return ""


def _subscribe_section(site_config: dict[str, Any]) -> str:
    """A 'stay updated' section: an email form when configured, RSS otherwise."""
    action = _subscribe_action(site_config)
    if not action:
        return ""
    return render_template("home/subscribe.html", action=action)


def _public_collection_notes(errors: list[str]) -> list[str]:
    notes: list[str] = []
    seen: set[str] = set()
    for error in errors:
        note = _public_collection_note(error)
        if note and note not in seen:
            seen.add(note)
            notes.append(note)
    return notes


def _public_collection_note(error: str) -> str:
    source = error.split(":", 1)[0].strip() or "Source"
    lowered = error.lower()
    if "browsertype.launch" in lowered or "playwright" in lowered and "executable doesn't exist" in lowered:
        return f"{source}: browser rendering unavailable; install Playwright browsers or disable rendered scan for this source."
    if "403 client error" in lowered or "forbidden" in lowered:
        return f"{source}: access was blocked by the source website during this scan."
    if "404 client error" in lowered or "not found" in lowered:
        return f"{source}: configured page was not found during this scan."
    if len(error) > 180:
        return error[:177].rstrip() + "..."
    return error


def _empty_opportunities_block(tracked_total: int, tracked_sources: int) -> str:
    """Shown in place of the results table when nothing is open — keeps the page
    feeling active off-season rather than blank."""
    count = f"{tracked_total} opportunit{'ies' if tracked_total != 1 else 'y'}"
    message = (
        "No opportunities matched every rule in the latest scan. That is normal off-season: "
        "most summer-school application deadlines open between December and April. "
        f"The radar checks {tracked_sources} trusted sources every Monday, Wednesday, and Friday, "
        f"with {count} currently tracked; deadline status is refreshed daily."
    )
    message_zh = (
        "目前没有项目通过最近一次扫描的全部规则。这在非申请季很正常：大多数暑校会在每年 "
        f"12 月至次年 4 月开放申请。雷达每周一、周三和周五检查 {tracked_sources} 个可信来源，"
        f"目前追踪 {tracked_total} 个项目，并每天刷新截止日期状态。"
    )
    return render_template("home/empty.html", message_en=message, message_zh=message_zh)


def render_site(
    candidates: list[Candidate],
    errors: list[str],
    site_config: dict[str, Any] | None = None,
    curated: list[dict[str, Any]] | None = None,
    tracked_sources: int = 0,
    programme_hrefs: dict[str, str] | None = None,
    topic_links_html: str = "",
    scan_manifest: dict[str, Any] | None = None,
    retained_archive_rows: list[str] | None = None,
    output_dir: Path | None = None,
    guide_links_html: str = "",
) -> str:
    if curated:
        candidates = [*candidates, *reviewed_candidates(curated)]
    groups: dict[str, list[Candidate]] = {}
    for item in candidates:
        if tier := public_tier(item):
            groups.setdefault(tier, []).append(item)
    for group in groups.values():
        group.sort(key=lambda c: c.deadline or date.max)
    funded = groups.get("funded", [])
    competitive = groups.get("competitive", [])
    low_fee = groups.get("low-fee", [])
    full = funded + low_fee
    near = _interleave_by_organizer(groups.get("self-funded", []))
    regular = _interleave_by_organizer(groups.get("unresolved", []))
    archive = _interleave_by_organizer([item for item in candidates if is_archive_candidate(item)])
    # Count only opportunities that could actually be surfaced, so the
    # "tracking N" figure matches the page.
    tracked_total = len(full) + len(competitive) + len(near) + len(regular)
    freshness = site_freshness(scan_manifest)
    updated = freshness.deadline_refresh_date.isoformat()
    source_scanned = (
        freshness.source_scan_date.isoformat() if freshness.source_scan_date else "Not available"
    )
    ordered = [*funded, *competitive, *low_fee, *near, *regular]
    tier_names = ("funded", "competitive", "low-fee", "self-funded", "unresolved")
    tier_counts = {name: len(groups.get(name, [])) for name in tier_names}
    rendered = [
        *(_candidate_row(c, "funded", index=i) for i, c in enumerate(funded, 1)),
        *(_candidate_row(c, "competitive") for c in competitive),
        *(_qualified_row(i, c) for i, c in enumerate(low_fee, 1)),
        *(_near_row(c) for c in near),
        *(_found_row(c) for c in regular),
    ]
    programme_hrefs = programme_hrefs or {}
    archive_rows = [
        _archive_row(candidate, programme_hrefs.get(edition_identity(candidate), "")) for candidate in archive
    ]
    archive_rows.extend(retained_archive_rows or [])
    public_notes = [{"en": error, "zh": _collection_note_zh(error)} for error in _public_collection_notes(errors)[:12]]
    filters = render_filters([*full, *competitive, *near, *regular])
    analytics = _analytics_snippet(site_config or {})
    coverage_warning = ""
    if freshness.persistent_failure_count:
        count = freshness.persistent_failure_count
        coverage_warning = render_template(
            "home/status_banner.html", variant="warning",
            message_en=f"Coverage is incomplete: {count} sources have failed at least 5 consecutive scans. See Sources & Coverage for details.",
            message_zh=f"来源覆盖不完整：{count} 个来源已连续至少 5 次扫描失败。详情见“来源与覆盖”。",
        )
    # Standalone callers still receive the complete document. The deployed
    # pages use this same ordered set for selections, indexes and all slices.
    def section_html(cards):
        parts = []
        for category, source in zip(("funded", "competitive", "qualified", "high", "found"), tier_names, strict=True):
            rows = "".join(html for tier, html in cards if tier == source)
            if rows:
                parts.append(_opportunity_section(rows, category))
        return "".join(parts)

    cards = [(tier, html) for tier, html in zip(
        [name for name, size in tier_counts.items() for _ in range(size)], rendered, strict=True
    )]
    upcoming = sorted(
        (c for c in candidates if is_upcoming_candidate(c)), key=lambda c: c.application_opens or date.max
    )
    opportunity_count = tracked_total
    context = dict(
        page_title=_SITE_TITLE,
        seo_head=seo_head(
            _SITE_URL,
            _SITE_DESCRIPTION,
            site_config or {},
            title=_SITE_TITLE,
            image_alt="Summa funded summer schools, winter schools, and research training",
            alternates=language_urls(""),
        ),
        tier_counts=tier_counts,
        nav=_site_nav(),
        open_count=tracked_total,
        archive_count=len(archive_rows),
        upcoming_count=len(upcoming),
        failure_count=freshness.persistent_failure_count,
        full_count=len(full),
        near_count=len(near),
        regular_count=len(regular),
        tracked_sources=tracked_sources,
        updated=updated,
        source_scanned=source_scanned,
        freshness_warning=_freshness_warning(freshness.source_scan_age_days)
        if freshness.source_scan_delayed
        else "",
        status_banner=_status_banner(opportunity_count, tracked_sources),
        coverage_warning=coverage_warning,
        opportunity_total=_bilingual(
            f"{opportunity_count} total · 15 per page · Deadline status refreshed {updated}",
            f"共 {opportunity_count} 条 · 每页 15 条 · 截止状态刷新于 {updated}",
        ),
        filters=filters,
        empty_html=_empty_opportunities_block(tracked_total, tracked_sources),
        topic_links=topic_links_html,
        guide_links=guide_links_html,
        upcoming_section=render_template("home/upcoming.html", candidates=upcoming),
        pagination=render_pagination(),
        notes_section=_notes_section(public_notes) if public_notes else "",
        subscribe_section=_subscribe_section(site_config or {}),
        how_section=_how_it_works_section(),
        about_section=_about_section(),
        faq_section=_faq_section(),
        footer=_footer_section(updated),
        analytics=analytics,
    )
    if output_dir is not None:
        from .site_directory import write_directory
        return write_directory(output_dir, context, ordered, cards, archive_rows, section_html)
    return render_template(
        "home.html", **context, view="full",
        jsonld=jsonld_block(ordered[:36], public_location=_public_location),
        opportunity_sections=section_html(cards) or context["empty_html"],
        archive_section=_archive_section("".join(archive_rows), len(archive_rows)) if archive_rows else "",
    )


def _freshness_warning(age_days: int | None) -> str:
    if age_days is None:
        message_en = "Source scan date is unavailable. Current listings may miss newly opened programmes."
        message_zh = "来源扫描日期不可用，当前列表可能遗漏新开放的项目。"
    else:
        message_en = (
            f"Source scan delayed ({age_days} days ago). Current listings may miss newly opened programmes."
        )
        message_zh = f"来源扫描已延迟（距今 {age_days} 天），当前列表可能遗漏新开放的项目。"
    return render_template(
        "home/status_banner.html",
        message_en=message_en,
        message_zh=message_zh,
        variant="warning",
    )


def _interleave_by_organizer(candidates: list[Candidate]) -> list[Candidate]:
    """Round-robin records by organizer without dropping or re-scoring them."""
    buckets: dict[str, list[Candidate]] = {}
    for candidate in candidates:
        buckets.setdefault(candidate.organizer.casefold(), []).append(candidate)
    interleaved: list[Candidate] = []
    while buckets:
        exhausted: list[str] = []
        for organizer, bucket in buckets.items():
            interleaved.append(bucket.pop(0))
            if not bucket:
                exhausted.append(organizer)
        for organizer in exhausted:
            del buckets[organizer]
    return interleaved


def _opportunity_section(rows: str, tier: str) -> str:
    variants = {
        "funded": {
            "title_key": "tier.funded", "title": "Funded Recommendations",
            "lead_key": "tier.funded.lead", "lead": "Programme support is available to admitted participants.",
            "table_class": "qualified-table",
        },
        "competitive": {
            "title_key": "tier.competitive", "title": "Competitive Funding",
            "lead_key": "tier.competitive.lead", "lead": "Awards depend on selection or additional eligibility requirements.",
            "table_class": "standard-table",
        },
        "qualified": {
            "title_key": "tier.qualified", "title": "Low-Fee and Free Programmes",
            "lead_key": "", "lead": "",
            "table_class": "qualified-table",
        },
        "high": {
            "title_key": "tier.high",
            "title": "Officially Verified Self-Funded Schools",
            "lead_key": "tier.high.lead",
            "lead": "Open programmes with clear official fees; listed separately from funded recommendations.",
            "table_class": "standard-table",
        },
        "found": {
            "title_key": "tier.found",
            "title": "More Official Programmes",
            "lead_key": "tier.found.lead",
            "lead": "Open official programmes that meet the basic format rules; no funding or affordability recommendation is made.",
            "table_class": "standard-table",
        },
    }
    return render_template(
        "home/opportunity_section.html",
        rows=rows,
        qualified=tier in {"funded", "qualified"},
        **variants[tier],
    )


def _notes_section(notes: list[dict[str, str]]) -> str:
    return render_template("home/notes.html", notes=notes)


def _qualified_row(index: int, candidate: Candidate) -> str:
    return _candidate_row(candidate, "qualified", index=index)


def _near_row(candidate: Candidate) -> str:
    return _candidate_row(candidate, "high-quality")


def _found_row(candidate: Candidate) -> str:
    return _candidate_row(candidate, "found")


def _archive_row(candidate: Candidate, programme_href: str = "") -> str:
    status_key, status_en = _library_status(candidate)
    return render_template(
        "home/archive_row.html",
        year=candidate.start_date.year if candidate.start_date else "",
        status_key=status_key,
        status_en=status_en,
        title=_bilingual(candidate.title, candidate.title_zh),
        organizer=_bilingual(candidate.organizer, candidate.organizer_zh),
        location=_bilingual(
            _public_location(candidate.location),
            candidate.location_zh or _public_location_zh(candidate.location),
        ),
        duration=_duration_cell(candidate),
        funding=_bilingual(_financial_summary_short(candidate), financial_summary_zh(candidate)),
        search=_row_attrs(candidate)["data-search"],
        detail_href=candidate_detail_href(candidate),
        programme_href=programme_href,
        official_url=safe_external_url(candidate.source_url or candidate.application_link),
    )


def _library_status(candidate: Candidate) -> tuple[str, str]:
    """Describe event timing independently from its closed application state."""
    today = current_date(date.today)
    start = candidate.start_date
    end = candidate.end_date or start
    if start is not None and start > today:
        return "library.upcoming_closed", "Upcoming · applications closed"
    if start is not None and start <= today and (end is None or end >= today):
        return "library.ongoing_closed", "Ongoing · applications closed"
    return "library.past_closed", "Past edition · applications closed"


def _archive_section(rows: str, count: int) -> str:
    return render_template("home/archive_section.html", rows=rows, count=count)


def _candidate_row(candidate: Candidate, status: str, *, index: int | None = None) -> str:
    official = safe_external_url(candidate.application_link or candidate.source_url)
    conditions = application_conditions(candidate)
    checklist = application_checklist(candidate, conditions=conditions)
    return render_template(
        "home/candidate_row.html",
        attrs=_row_attrs(candidate, status, conditions, checklist),
        checks=[note for note in checklist.rows if note["key"] == "access" or note["key"] in CHECK_KEYS],
        support=[(SUPPORT_ROWS[n["key"]], n) for n in checklist.rows if SUPPORT_ROWS.get(n["key"]) in checklist.benefits],
        index=index,
        detail_href=candidate_detail_href(candidate),
        title=_bilingual(candidate.title, candidate.title_zh),
        is_new=candidate.is_new,
        organizer=_bilingual(candidate.organizer, candidate.organizer_zh),
        location=_bilingual(
            _public_location(candidate.location),
            candidate.location_zh or _public_location_zh(candidate.location),
        ),
        duration_evidence=_evidence_text(candidate.duration_evidence),
        deadline_evidence=_evidence_text(candidate.deadline_evidence),
        funding_evidence=_evidence_text(candidate.funding_evidence),
        duration=_duration_cell(candidate),
        deadline=_candidate_deadline_cell(candidate),
        funding=_bilingual(_financial_summary_short(candidate), financial_summary_zh(candidate)),
        topics=_bilingual(
            topics_label(candidate_topics(candidate)) or "Research training",
            topics_label_zh(candidate_topics(candidate)) or "科研训练",
        ),
        official_url=official,
    )


def _evidence_text(evidence: str) -> str:
    text = evidence.strip()
    return text[:297].rstrip() + "..." if len(text) > 300 else text


def _row_attrs(
    candidate: Candidate, status: str | None = None, conditions: ApplicationConditions | None = None,
    checklist: ApplicationChecklist | None = None,
) -> dict[str, str]:
    status = status or ("qualified" if candidate.fully_qualified else "found")
    status_labels = {
        "qualified": ("Low fee", "低费用"),
        "funded": ("Funding offered", "提供资助"),
        "competitive": ("Competitive funding", "竞争性资助"),
        "high-quality": ("Verified self-funded", "官网核实自费"),
        "found": ("Official listing", "官网项目"),
    }
    status_en, status_cn = status_labels.get(status, (status, status))
    from .financial_normalization import registration_only_free
    if status == "qualified" and registration_only_free(candidate):
        status_en, status_cn = "Free registration", "免费注册"
    if status == "high-quality" and financial_terms(candidate).fee_status == "provisional":
        status_en, status_cn = "Self-funded · fee provisional", "自费 · 价格待确认"
    funding = public_tier(candidate) or candidate.financial_access_status
    topics = "|".join(topic.lower() for topic in candidate_topics(candidate))
    checklist = checklist or application_checklist(candidate, conditions=conditions)
    facets = filter_values(candidate, conditions, checklist)
    countries = facets["country"].split("|")
    searchable = " ".join(
        [
            candidate.title,
            candidate.title_zh,
            candidate.organizer,
            candidate.organizer_zh,
            candidate.location,
            candidate.location_zh,
            candidate.type,
            ", ".join(candidate.topic_keywords),
            topics_label_zh(candidate.topic_keywords, limit=len(candidate.topic_keywords)),
            candidate.eligibility,
            candidate.summary,
            candidate.summary_zh,
            candidate.eligibility_zh,
            *(note[field] for note in checklist.rows for field in ("label", "en", "label_zh", "zh")),
            *countries,
            *(COUNTRIES.get(country, "") for country in countries),
        ]
    ).lower()
    attrs = {
        "data-programme-kind": "summer-research" if candidate.type == "summer_research_programme" else "research-school",
        "data-status": status,
        "data-edition": edition_identity(candidate),
        **{f"data-{key}": value for key, value in facets.items()},
        "data-status-label-en": status_en,
        "data-status-label-zh": status_cn,
        "data-funding": funding,
        "data-deadline": candidate.deadline_status,
        "data-date": candidate.deadline.isoformat() if candidate.deadline else "",
        "data-topics": topics,
        "data-new": "true" if candidate.is_new else "false",
        "data-confidence": str(candidate.extraction_confidence),
        "data-search": searchable,
    }
    return attrs


def _analytics_snippet(site_config: dict[str, Any]) -> str:
    analytics = site_config.get("analytics", {})
    provider = str(analytics.get("provider", "none")).lower()
    if provider == "cloudflare":
        token = str(analytics.get("cloudflare_token", "")).strip()
        if not token:
            return ""
        return render_template("components/analytics.html", provider=provider, token=token, code="")
    if provider == "goatcounter":
        code = str(analytics.get("goatcounter_code", "")).strip()
        if not code:
            return ""
        return render_template("components/analytics.html", provider=provider, token="", code=code)
    return ""
