"""Build the funding guide from the same public records as the directory."""

from __future__ import annotations

from pathlib import Path

from .atomic_io import write_text_atomic
from .site_assets import render_template
from .site_layout import footer_section, site_nav
from .site_localization import language_urls, localize_html, read_i18n_contract
from .site_seo import SITE_URL, seo_head

PATH = "funding.html"
TIERS = ("funded", "competitive", "low-fee", "self-funded", "unresolved")
METADATA = {
    "en": (
        "Summer school funding, scholarships and fees | Summa",
        "Compare open research schools with funding, competitive grants and low fees. "
        "Check deadlines and what participants pay for travel, meals and accommodation.",
    ),
    "zh": (
        "暑校与短期科研项目资助指南 | Summa",
        "哪些暑校、冬校和短期科研项目提供资助？对比开放申请的项目、竞争性奖学金和低费用机会，核对注册费、食宿、差旅与截止日期。",
    ),
}


def _groups(api: dict) -> list[dict]:
    """Give concrete examples without interpreting awards as guaranteed benefits."""
    by_tier: dict[str, list[dict]] = {key: [] for key in TIERS}
    for row in api["opportunities"]:
        if row["application_status"] == "open" and row["funding_tier"] in by_tier:
            by_tier[row["funding_tier"]].append(row)
    groups = []
    for key, rows in by_tier.items():
        examples = []
        for row in sorted(rows, key=lambda r: (r["application_deadline"] or "9999", r["title"])):
            if not row["source_url"]:
                continue
            examples.append({
                "item": row,
                "href": row["language_urls"]["en"].removeprefix(SITE_URL + "en/"),
                "session_deadlines": any(s["application_deadline"] for s in row["sessions"]),
            })
            if len(examples) == 3:
                break
        groups.append({"key": key, "count": len(rows), "examples": examples})
    return groups


def write_funding_guide(output_dir: Path, api: dict, *, i18n_source: str, guide_links: str = "") -> None:
    i18n = read_i18n_contract(i18n_source)
    title, description = METADATA["en"]
    html = render_template(
        "funding.html",
        title=title,
        groups=_groups(api),
        guide_links=guide_links,
        refreshed=api["deadline_refresh_date"],
        scanned=api["source_scan_date"],
        nav=site_nav(home="index.html"),
        footer=footer_section(api["deadline_refresh_date"]),
        seo_head=seo_head(SITE_URL + PATH, description, {}, title=title, alternates=language_urls(PATH)),
    )
    for directory, lang in (("", "en"), ("en", "en"), ("zh", "zh")):
        title, description = METADATA[lang]
        localized = localize_html(
            html, language=lang, page_path=PATH, root_prefix="../" if directory else "",
            title=title, description=description, i18n=i18n,
        )
        write_text_atomic(output_dir / directory / PATH, localized)
