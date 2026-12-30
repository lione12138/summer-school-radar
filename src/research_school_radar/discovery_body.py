"""Identify a single announcement when CMS landmarks describe interface widgets."""
from __future__ import annotations

from copy import deepcopy
import re

from bs4 import BeautifulSoup, Tag

from .date_extraction import _date_ranges
from .programme_scope import PROGRAMME_RE
from .utils import clean_space


def _prune(root: Tag) -> None:
    for node in root.select("footer, aside, body > header, [role=contentinfo], .d-none, [hidden]"):
        node.decompose()
    for node in root.find_all(style=re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)):
        node.decompose()


def outside_announcement(soup: BeautifulSoup, main: Tag) -> Tag | None:
    """An empty or controls-only landmark may precede a separate article column."""
    if not soup.body:
        return None
    empty = not main.get_text(strip=True)
    if not empty:
        controls = main.select("a, button")
        if (len(controls) < 2 or PROGRAMME_RE.search(main.get_text(" "))
                or any(re.search(r"\w", s) and not s.find_parent(["a", "button"]) for s in main.strings)):
            return None
    _prune(soup.body)
    headings = [h for h in soup.body.select("h1") if PROGRAMME_RE.search(h.get_text(" ", strip=True))]
    if len(headings) != 1 or main in headings[0].parents:
        return None
    for block in headings[0].find_parents(["article", "section", "div"]):
        if len(block.select("h1")) != 1 or block.select_one("article, main, [role=main]"):
            return None
        if empty:
            return block if block.select_one("h2") else None
        if block.select_one("h2, h3") and block.select_one("p"):
            return block
    return None


def _linked_panels(root: Tag) -> None:
    """Keep switchable panels only when every tab has a visible, local control."""
    for active in root.select('.tab-content[aria-hidden="false"]'):
        group = active.parent
        panels = group.find_all(class_="tab-content", recursive=False)
        if len(panels) < 2 or any(p is not active and p.get("aria-hidden") != "true" for p in panels):
            continue
        ids = [p.get("data-id") or p.get("id") for p in panels]
        if not all(ids) or len(set(ids)) != len(ids):
            continue
        controls = [
            a["href"] for a in group.select('a[href^="#"]:not([aria-hidden=true], [aria-disabled=true], [disabled])')
            if a.get_text(strip=True)
            and not a.find_parent(attrs={"aria-hidden": "true"}) and not a.find_parent(class_="tab-content")
            and not PROGRAMME_RE.search(a.get_text(" ", strip=True))
        ]
        if any(controls.count("#" + key) != 1 for key in ids) or group.select_one("h1, article"):
            continue
        if any(PROGRAMME_RE.search(h.get_text(" ", strip=True)) for h in group.select("h2, h3")):
            continue
        for panel in panels:
            panel.attrs.pop("aria-hidden", None)


def timeline_announcement(main: Tag | None, title: str) -> Tag | None:
    """Milestones may each carry articleBody schema even on a single course page."""
    if not main or not PROGRAMME_RE.search(title):
        return None
    if not main.select_one('li[class*="timeline"] [itemprop=articleBody]'):
        return None
    root = deepcopy(main)
    _prune(root)
    _linked_panels(root)
    for node in root.select('[aria-hidden="true"]'):
        node.decompose()
    if root.select_one("article, #content-section") or len(root.select("h1")) > 1:
        return None
    bodies = root.select("[itemprop=articleBody]")
    items = [node.find_parent("li") for node in bodies]
    if (len(items) < 2 or not all(items) or len({id(item) for item in items}) != len(items)
            or any(item.parent is not items[0].parent for item in items)):
        return None
    ranges = _date_ranges(clean_space(root.get_text(" ")))
    if len(ranges) != 1:
        return None
    # One milestone can repeat the event label, e.g. "Summer School 2027".
    # A second call or a different edition is a listing, not a schedule.
    labels = [h.get_text(" ", strip=True) for item in items for h in item.select("h2, h3, h4")
              if PROGRAMME_RE.search(h.get_text(" ", strip=True))]
    if len(labels) > 1 or any(
        label.removesuffix(f" {ranges[0][0].year}").casefold() not in title.casefold() for label in labels
    ):
        return None
    return root
