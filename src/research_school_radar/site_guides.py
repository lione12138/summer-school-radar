"""Static, bilingual answers backed by the public edition list and its visible citations."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

from .atomic_io import write_text_atomic
from .guide_selection import GUIDES, Guide, select_guides
from .models import Candidate
from .programme_catalog import edition_identity
from .site_assets import render_template
from .site_detail import _official_evidence, eligibility_source_url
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


def _entry(row: dict, guide: Guide, evidence: dict, eligibility_url: str) -> dict:
    detail = row["language_urls"]["en"].removeprefix(SITE_URL + "en/")
    funding = evidence.get("funding", {})
    funding_url = funding.get("url") if row["funding_tier"] in {"funded", "competitive"} else ""
    proof = eligibility_url if guide.anchor == "eligibility" else evidence[guide.anchor.removeprefix("evidence-")]["url"]
    if guide.key == "worldwide-applications":
        proof = next((note["url"] for note in row.get("application_brief", []) if note["key"] == "access"), proof)
    return {
        "item": row, "href": "../" + detail,
        "proof": proof, "funding_url": funding_url,
        "condition": _condition(row, funding["text"]) if funding_url else "",
        "countries_zh": "、".join(COUNTRIES.get(name, name) for name in row["countries"]),
        "session_deadlines": any(s.get("application_deadline") for s in row["sessions"]),
    }


def _condition(row: dict, quote: str) -> str:
    """Highlight explicit limits without inferring restrictions from a provider name."""
    text = " ".join(quote.casefold().replace("’", "'").split())
    if "only students from the project's partner universities" in text:
        return "partners"
    if "only participants from developing countries (as defined by the imu" in text and "eligible for funding" in text:
        return "imu"
    if "must be nominated by their director of graduate studies" in row["eligibility"].casefold():
        return "nomination"
    return ""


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


def write_guides(
    output_dir: Path, api: dict, candidates: list[Candidate], *, i18n_source: str,
) -> tuple[str, dict[str, list[Guide]]]:
    """Regenerate even empty guides so saved links can never show a previous day's calls."""
    by_id = {edition_identity(c): c for c in candidates}
    pages = {guide: GuidePage(guide, []) for guide in GUIDES}
    for row in api["opportunities"]:
        if row["application_status"] != "open":
            continue
        candidate = by_id[row["edition_id"]]
        evidence = _official_evidence(candidate)
        for guide in select_guides(row, evidence, api["deadline_refresh_date"]):
            pages[guide].entries.append(_entry(row, guide, evidence, eligibility_source_url(candidate)))

    i18n = read_i18n_contract(i18n_source)
    related: dict[str, list[Guide]] = {}
    for page in pages.values():
        if page.indexable:
            for entry in page.entries:
                related.setdefault(entry["item"]["edition_id"], []).append(page.guide)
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
    return guide_navigation(list(pages.values())), related
