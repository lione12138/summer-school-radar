"""Build navigable pages and lazy indexes from the same approved rows."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

from bs4 import BeautifulSoup

from .atomic_io import write_text_atomic
from .models import Candidate
from .site_assets import render_template, read_static_asset
from .site_components import public_location
from .site_localization import localize_html, read_i18n_contract
from .site_layout import site_nav
from .site_paths import candidate_detail_href
from .site_seo import jsonld_block

PAGE_SIZE = 15
_DIRECTORY = {"en": "All research opportunities", "zh": "全部科研项目"}
_LIBRARY = {"en": "Past editions", "zh": "历届项目"}
_DESCRIPTIONS = {
    "explore": {
        "en": "Compare open summer schools, winter schools and research programmes by subject, location, "
              "funding and application deadline. Follow official links to apply.",
        "zh": "查找正在接受申请的全球暑校、冬校和短期科研项目。按学科、地点和资助条件筛选，比较费用与截止日期，前往主办方官网申请。",
    },
    "library": {
        "en": "Review past research schools and short programmes. Compare previous dates, fees and funding "
              "to plan for the next application cycle.",
        "zh": "查阅往届暑校、冬校与短期科研项目的举办时间、申请截止日期、费用和资助情况，为下一轮申请做准备。",
    },
}


def _asset(root: Path, prefix: str, payload, *, api: str = "") -> str:
    content = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    filename = f"{prefix}-{sha256(content.encode()).hexdigest()[:16]}.json"
    write_text_atomic(root / "assets" / "data" / filename, content)
    if api:
        write_text_atomic(root / "api" / api, content)
    return filename


def _path(view: str, page: int) -> str:
    return f"{view}-{page}.html" if page > 1 else f"{view}.html"


def _prepare(rows: list[str], archive: bool):
    """Extract only public UI fields. Do not serialize full candidate objects."""
    records, text, clean_rows = [], {}, []
    for i, html in enumerate(rows):
        tag = BeautifulSoup(html, "html.parser").find(True)
        if archive:
            key = tag.select_one("h3 a")["href"]
            record = {"id": key, "year": tag.get("data-year", "")}
        else:
            key = tag["data-edition"]
            record = {"id": key, "kind": tag["data-programme-kind"], "fresh": tag["data-new"]}
            for field in ("country", "level", "month", "benefit", "access", "condition", "topics", "funding", "date"):
                record[field] = tag.get(f"data-{field}", "")
        if key in text:
            raise ValueError(f"Duplicate published directory entry: {key}")
        text[key] = tag.get("data-search", "")
        record["pos"] = i
        records.append(record)
        clean_rows.append(re.sub(r' data-search="[^"]*"', "", html, count=1))
    return records, text, clean_rows


def _indexes(root: Path, view: str, rows: list[str], i18n: dict):
    archive = view == "library"
    records, texts, clean = _prepare(rows, archive)
    table = {"version": 1, "page_size": PAGE_SIZE, "rows": records}
    index = _asset(root, view, table, api="" if archive else "directory.json")
    search = _asset(root, view + "-search", texts, api="" if archive else "search.json")
    chunks = {"en": [], "zh": []}
    for lang in chunks:
        for start in range(0, len(clean), PAGE_SIZE):
            rendered = localize_html(
                "".join(clean[start:start + PAGE_SIZE]), language=lang, page_path=view + ".html",
                root_prefix="../", i18n=i18n,
            )
            selector = ".library-card" if archive else "tr[data-edition]"
            cards = BeautifulSoup(rendered, "html.parser").select(selector)
            if len(cards) != len(clean[start:start + PAGE_SIZE]):
                raise ValueError(f"Missing {view} rows in {lang} chunk")
            chunks[lang].append(_asset(root, f"{view}-{lang}", [str(card) for card in cards]))
    return clean, dict(index=index, search=search, chunks=chunks, years=sorted(
        {rec["year"] for rec in records if rec.get("year")}, reverse=True,
    ))


def _picks(items: list[Candidate], limit: int) -> list[int]:
    selected, counts = [], {}
    for n, item in enumerate(items):
        org = item.organizer.casefold()
        if counts.get(org, 0) < 2:
            selected.append(n)
            counts[org] = counts.get(org, 0) + 1
        if len(selected) == limit:
            break
    return selected


def _highlights(items: list[Candidate], cards: list[tuple[str, str]], exclude: set[str] | None = None):
    order = sorted((n for n, c in enumerate(items) if c.deadline and (exclude is None or (c.is_new and candidate_detail_href(c) not in exclude))),
                   key=lambda n: items[n].deadline)
    return [dict(c=items[n], href=candidate_detail_href(items[n]), tier=cards[n][0]) for n in order[:4]]


def write_directory(
    root: Path, context: dict, ordered: list[Candidate], cards: list[tuple[str, str]],
    archive: list[str], sections: Callable,
) -> str:
    i18n = read_i18n_contract(read_static_asset("js/i18n.js"))
    counts = context["tier_counts"]
    count = counts["funded"]
    selected = _picks(ordered[:count], 6) + [
        count + i for i in _picks(ordered[count:count + counts["competitive"]], 4)
    ]
    home = ""
    for view, title in (("explore", _DIRECTORY), ("library", _LIBRARY)):
        data = archive if view == "library" else [html for _, html in cards]
        clean, assets = _indexes(root, view, data, i18n)
        total = max(1, (len(data) + PAGE_SIZE - 1) // PAGE_SIZE)
        paths = [_path(view, n + 1) for n in range(total)]
        for directory in (root, root / "en", root / "zh"):
            for old in directory.glob(f"{view}-[0-9]*.html"):
                if old.name not in paths:
                    old.unlink()
        for page, name in enumerate(paths, 1):
            start = (page - 1) * PAGE_SIZE
            part = clean[start:start + PAGE_SIZE]
            subset = [(cards[start + i][0], row) for i, row in enumerate(part)] if view == "explore" else []
            html = render_template(
                "home.html", **{**context, "nav": site_nav("index.html")}, view=view, page=page, paths=paths, assets=assets,
                first=start + 1 if part else 0, last=start + len(part),
                opportunity_sections=sections(subset) or context["empty_html"],
                archive_section=render_template("home/archive_section.html", rows="".join(part), count=len(data),
                                                years=assets["years"], paged=True) if view == "library" else "",
                jsonld=jsonld_block(ordered[start:start + PAGE_SIZE], public_location=public_location, website=False)
                if view == "explore" else "",
            )
            for lang, prefix in (("en", ""), ("en", "en"), ("zh", "zh")):
                label = title[lang] + (f" · {page}" if page > 1 else "") + " | Summa"
                description = _DESCRIPTIONS[view][lang]
                if total > 1:
                    description = (f"第 {page} 页，共 {total} 页。" if lang == "zh" else f"Page {page} of {total}. ") + description
                localized = localize_html(
                    html, language=lang, page_path=name, root_prefix="../" if prefix else "",
                    title=label, description=description, i18n=i18n,
                    jsonld_text_map={c.title: c.title_zh for c in ordered[start:start + PAGE_SIZE] if c.title_zh},
                )
                write_text_atomic(root / prefix / name, localized)
        if view == "explore":
            urgent = _highlights(ordered, cards)
            home = render_template(
                "home.html", **context, view="home",
                jsonld=jsonld_block([ordered[n] for n in selected], public_location=public_location),
                opportunity_sections=sections([(cards[n][0], clean[n]) for n in selected]),
                urgent=urgent, latest=_highlights(ordered, cards, {entry["href"] for entry in urgent}),
            )
    return home
