"""Static, bilingual answers backed by the public edition list and its visible citations."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

from .atomic_io import write_text_atomic
from .guide_selection import GUIDES, Guide, select_guide
from .models import Candidate
from .programme_catalog import edition_identity
from .site_assets import render_template
from .site_detail import _official_evidence
from .site_funding_guide import TIERS
from .site_layout import footer_section, site_nav
from .site_localization import language_urls, localize_html, read_i18n_contract
from .site_seo import SITE_URL, seo_head
from .venue_facets import COUNTRIES


@dataclass
class GuidePage:
    guide: Guide
    entries: list[dict]

    @property
    def indexable(self) -> bool:
        return len({entry["item"]["programme_id"] for entry in self.entries}) >= 2

    def heading(self, zh: bool) -> str:
        years = {(entry["item"]["start_date"] or "")[:4] for entry in self.entries}
        label = self.guide.zh if zh else self.guide.en
        if len(years) == 1 and "" not in years:
            year = next(iter(years))
            return f"{year} 年{label}" if zh else f"{label} {year}"
        return label


def guide_navigation(pages: list[GuidePage]) -> str:
    return render_template("components/guide_links.html", pages=[p for p in pages if p.indexable]).strip()


def guide_markdown(paths: set[str]) -> str:
    return "".join(
        f"- [{label}]({SITE_URL}{lang}/{guide.path})\n"
        for guide in GUIDES for lang, label in (("en", guide.en), ("zh", guide.zh))
        if f"{lang}/{guide.path}" in paths
    )


def _entry(row: dict, guide: Guide, evidence: dict) -> dict:
    detail = row["language_urls"]["en"].removeprefix(SITE_URL + "en/")
    return {
        "item": row, "href": "../" + detail,
        "proof": evidence.get(guide.anchor.removeprefix("evidence-"), {}).get("url") or row["source_url"],
        "countries_zh": "、".join(COUNTRIES.get(name, name) for name in row["countries"]),
        "session_deadlines": any(s.get("application_deadline") for s in row["sessions"]),
    }


def _jsonld(page: GuidePage, ordered: list[dict], lang: str) -> str:
    zh = lang == "zh"
    tag = "zh-Hans" if zh else "en"
    payload = {
        "@context": "https://schema.org", "@type": "CollectionPage",
        "name": page.heading(zh), "inLanguage": tag,
        "url": SITE_URL + lang + "/" + page.guide.path,
        "mainEntity": {
            "@type": "ItemList", "numberOfItems": len(ordered),
            "itemListElement": [
                {"@type": "ListItem", "position": i, "url": row["language_urls"][tag],
                 "name": (row["title_zh"] if zh else "") or row["title"]}
                for i, row in enumerate(ordered, 1)
            ],
        },
    }
    encoded = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    return render_template("components/jsonld.html", payload=encoded)


def write_guides(output_dir: Path, api: dict, candidates: list[Candidate], *, i18n_source: str) -> str:
    """Regenerate even empty guides so saved links can never show a previous day's calls."""
    by_id = {edition_identity(c): c for c in candidates}
    pages = {guide: GuidePage(guide, []) for guide in GUIDES}
    for row in api["opportunities"]:
        if row["application_status"] != "open":
            continue
        evidence = _official_evidence(by_id[row["edition_id"]])
        guide = select_guide(row, evidence, api["deadline_refresh_date"])
        if guide:
            pages[guide].entries.append(_entry(row, guide, evidence))

    i18n = read_i18n_contract(i18n_source)
    for page in pages.values():
        page.entries.sort(key=lambda entry: (entry["item"]["application_deadline"], entry["item"]["title"]))
        groups = [(tier, [e for e in page.entries if e["item"]["funding_tier"] == tier]) for tier in TIERS]
        groups = [(tier, entries) for tier, entries in groups if entries]
        ordered = [e["item"] for _, entries in groups for e in entries]
        path = page.guide.path
        for directory, lang in (("", "en"), ("en", "en"), ("zh", "zh")):
            zh = lang == "zh"
            title = page.heading(zh) + " | Summa"
            description = page.guide.description_zh if zh else page.guide.description
            html = render_template(
                "guide.html", zh=zh, title=title, heading=page.heading(zh), guide=page.guide,
                groups=groups, count=len(ordered), api=api,
                others=[p for p in pages.values() if p.indexable and p is not page],
                nav=site_nav(home="../index.html", root="../"),
                footer=footer_section(api["deadline_refresh_date"], root="../"),
                seo_head=seo_head(SITE_URL + path, description, {}, title=title, asset_prefix="../",
                                  alternates=language_urls(path), indexable=page.indexable),
                jsonld=_jsonld(page, ordered, lang) if page.indexable else "",
            )
            result = localize_html(html, language=lang, page_path=path, root_prefix="../../" if directory else "../",
                                   i18n=i18n, title=title, description=description)
            write_text_atomic(output_dir / directory / path, result)
    return guide_navigation(list(pages.values()))
