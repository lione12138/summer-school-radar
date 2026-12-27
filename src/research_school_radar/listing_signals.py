"""Local evidence for choosing a detail page. These signals never supply record fields."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from bs4 import Tag

from .date_extraction import _date_ranges
from .discovery_filter import discovery_rejection_reason
from .edition_links import _edition, _usable, _words
from .models import Page
from .programme_scope import PROGRAMME_RE
from .run_date import current_date
from .search import SearchResult
from .utils import clean_space


_NON_CALL = re.compile(
    r"\b(?:election of officers|submit (?:a |your )?(?:training |short )?course|"
    r"seed funding call|project funding|membership application|call for (?:topics|instructors)|"
    r"visa application cent(?:re|er)s?|my (?:funding|event) applications|fund your network|funding database)\b", re.I,
)
_CLOSED = re.compile(r"\b(?:cancelled|canceled|closed|postponed|virtual|online.only|call for topics)\b", re.I)


def unrelated_navigation(label: str, href: str) -> bool:
    """Do not spend every fetch on an IT menu just because its path says applications."""
    path = urlsplit(href).path.casefold()
    if PROGRAMME_RE.search(label) and not re.search(r"\b(?:submit|call for)\b", label, re.I):
        return False
    return ("/it-services/" in path and "applications" in path
            or bool(_NON_CALL.search(label) or _NON_CALL.search(_words(path))))


def dated_fellowship(page: Page) -> bool:
    """A registration notice with fellowships may not use the word 'application'."""
    if (page.stale_if_error or page.source.layer == "discovery" or not PROGRAMME_RE.search(page.title)
            or not re.search(r"\bfellowships? (?:is|are) available\b", page.text, re.I)
            or not re.search(r"\bregistration(?: for [^.!?]{1,45})? (?:will open|is (?:now )?open|opens)\b", page.text, re.I)):
        return False
    if re.search(r"\b(?:no|zero|0) fellowships?|registration (?:is |has )?closed\b", page.text, re.I):
        return False
    dates = _date_ranges(page.text)
    return len(dates) == 1 and dates[0][0] > current_date(page.fetched_at)


def _website(page: Page, anchor: Tag, href: str) -> bool:
    # The same "Website" caption can occur on every edition. The dated slug
    # and the single-link event card must independently identify the same year.
    slug = _words(urlsplit(href).path.rstrip("/").split("/")[-1])
    if not _edition(slug, href):
        return False
    card = anchor.find_parent(["div", "article", "li", "tr"])
    if not card or len(card.select("a[href]", limit=2)) != 1 or card.select_one('[hidden], [aria-hidden=true]'):
        return False
    text = clean_space(card.get_text(" "))
    if len(text) > 360 or _CLOSED.search(text) or _CLOSED.search(slug):
        return False
    today = current_date(page.fetched_at)
    dates = _date_ranges(text)
    if len(dates) != 1 or dates[0][0] <= today or str(dates[0][0].year) not in slug.split():
        return False
    hint = SearchResult(title=slug, url=href, snippet=text, query="")
    return not discovery_rejection_reason(hint, current_year=today.year)


def _training_reference(page: Page, anchor: Tag, label: str, href: str) -> bool:
    # The title of an academy alone can refer to the society itself.
    if anchor.parent.name != "p" or _words(urlsplit(href).path.rstrip("/").split("/")[-1]) != label:
        return False
    text = clean_space(anchor.parent.get_text(" "))
    if len(text) > 950 or _CLOSED.search(text) or not re.search(r"\btraining\b", text, re.I):
        return False
    dates = _date_ranges(text)
    if len(dates) != 1 or dates[0][0] <= current_date(page.fetched_at):
        return False
    year = str(dates[0][0].year)
    return bool(re.search(rf"\b(?:{year} {re.escape(label)}|{re.escape(label)} {year})\b", _words(text)))


def _redirected_school(page: Page, label: str, href: str) -> bool:
    # A retired school URL can redirect to the lab homepage. Require both the
    # registered name and its old slug to match the new institutional page.
    origin, home, target = map(urlsplit, (page.source.url, page.url, href))
    base = (target.hostname or "").removeprefix("www.")
    if (home.path.rstrip("/") or not home.hostname or not origin.hostname
            or "." not in base or not base.endswith((".gov", ".edu"))
            or not all(host == base or host.endswith("." + base) for host in (origin.hostname, home.hostname))):
        return False
    token = _words(origin.path.rstrip("/").split("/")[-1])
    return (len(token) >= 3 and token in _words(target.path).split() and len(label.split()) >= 3
            and (" " + _words(page.source.name)).endswith(" " + label))


def _visible_link(anchor: Tag) -> bool:
    if anchor.has_attr("hidden") or anchor.get("aria-hidden") == "true" or anchor.find_parent(hidden=True):
        return False
    hidden = anchor.find_parent(attrs={"aria-hidden": "true"})
    if not hidden:
        return True
    # A collapsed navigation menu is reachable through its own disclosure.
    trigger = hidden.find_previous_sibling()
    return bool(hidden.name == "ul" and hidden.get("id") and hidden.find_parent("nav")
                and not hidden.find_parent(attrs={"aria-hidden": "true"})
                and trigger and trigger.name == "button" and not trigger.has_attr("disabled")
                and trigger.get("aria-controls") == hidden["id"] and trigger.get("aria-expanded") == "false")


_REGISTRATION = {"register", "fees and registration", "registration and fees", "view registration options"}


def _annual_school_link(page: Page, label: str, href: str) -> bool:
    """A school homepage can link to the cohort by acronym and year alone."""
    home, target = urlsplit(page.url), urlsplit(href)
    if (page.source.source_type != "summer_school" or home.netloc != target.netloc
            or home.path.rstrip("/") or not re.search(r"\bschool\b", page.title, re.I)):
        return False
    annual = re.fullmatch(r"/(20\d{2})(/register|/registration)?/?", target.path)
    if not annual:
        return False
    year = annual[1]
    if annual[2]:
        if label not in _REGISTRATION or year not in page.text:
            return False
    else:
        name = label.removeprefix("explore ").removesuffix(" " + year)
        if (not label.endswith(" " + year) or not re.fullmatch(r"[a-z]{3,12}", name)
                or not _words(page.title).startswith(name + " ")):
            return False
    today = current_date(page.fetched_at)
    return any(s > today and str(s.year) == year for s, _, _ in _date_ranges(page.text))


def contextual_link(page: Page, anchor: Tag, label: str, href: str) -> bool:
    """Resolve otherwise unranked references only inside the original link budget."""
    label = label.casefold()
    annual = label in _REGISTRATION or bool(re.search(r" 20\d{2}$", label))
    if not (annual or label in {"website", "official website", "fellowships"}
            or label.endswith((" academy", " school"))):
        return False
    if page.stale_if_error or not _usable(href) or not _visible_link(anchor):
        return False
    if annual:
        return _annual_school_link(page, label, href)
    target, home = urlsplit(href), urlsplit(page.url)
    if label in {"website", "official website"}:
        return (page.source.source_type == "community_index" and "." in target.hostname
                and target.hostname.rsplit(".", 1)[-1].isalpha() and _website(page, anchor, href))
    if label.endswith(" school") and page.source.source_type == "summer_school":
        return _redirected_school(page, label, href)
    if target.netloc != home.netloc:
        return False
    if label == "fellowships":
        root = home.path.rstrip("/") + "/"
        return bool(root != "/" and target.path.startswith(root)
                    and re.fullmatch(r"fellowships(?:/|\.(?:php|html?))?", target.path[len(root):], re.I)
                    and dated_fellowship(page))
    return label.endswith(" academy") and _training_reference(page, anchor, label, href)
