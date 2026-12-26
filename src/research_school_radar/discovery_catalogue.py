"""Search listings are link hints only. Each selected school must prove its own call."""
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .discovery_filter import _named_title, discovery_rejection_reason
from .edition_links import _AMBIGUOUS, _YEAR, _teaching_dates_agree, _usable, _words
from .models import Page
from .programme_scope import PROGRAMME_RE
from .run_date import current_date
from .search import SearchResult


_DIRECTORY = re.compile(r"\b(?:schools|courses|events|programmes|programs|opportunities)\b", re.I)
_SKIP = re.compile(r"\b(?:online only|fully online|virtual|closed|cancelled|canceled|past event)\b", re.I)
_HIDDEN = '[hidden], [aria-hidden="true"]'


def _name(text):
    return " ".join(_YEAR.sub("", _words(text)).split())


def _card(anchor):
    label = (anchor.find(["strong", "h2", "h3", "h4"]) or anchor).get_text(" ", strip=True)
    card = anchor.find_parent(["article", "li", "details"])
    if _words(label) in {"read more", "learn more", "details", "more information", "view details"}:
        card = card or anchor.find_parent("section")
        if not card or len(card.select("a[href]")) != 1:
            return "", None
        headings = card.select("h2,h3,h4,summary")
        return (headings[0].get_text(" ", strip=True), card) if len(headings) == 1 else ("", None)
    return label, card or anchor


def _edition_year(label, path, card, today):
    text = card.get_text(" ", strip=True)
    if _SKIP.search(_words(text)):
        return None
    years = set(_YEAR.findall(_words(f"{label} {path}")))
    for field in card.select("dt"):
        value = field.find_next_sibling("dd")
        if _words(field.get_text()) == "start date" and value:
            raw = value.get_text(strip=True)
            years.update(_YEAR.findall(raw))
            if re.fullmatch(r"\d{4}-\d\d-\d\d|\d\d-\d\d-\d{4}", raw):
                start = _safe_parse_date(raw)
                if start is None or start <= today:
                    return None
    for start, end, _ in _date_ranges(text):
        if start <= today:
            return None
        years.update((str(start.year), str(end.year)))
    if len(years) == 1:
        year = int(years.pop())
        if year in {today.year, today.year + 1}:
            return year
    return None


def catalogue_links(page, root, title):
    """None denotes a non-directory. A recognized directory can yield zero usable links."""
    if not _DIRECTORY.search(title) or PROGRAMME_RE.search(title):
        return None
    today = current_date(page.fetched_at)
    names, links = set(), {}
    for anchor in root.select("a[href]"):
        if (anchor.has_attr("hidden") or anchor.get("aria-hidden") == "true"
                or anchor.find_parent(["header", "footer", "aside", "form"])
                or anchor.find_parent(hidden=True) or anchor.find_parent(attrs={"aria-hidden": "true"})
                or anchor.find_parent(role="complementary")):
            continue
        label, card = _card(anchor)
        if (not PROGRAMME_RE.search(label) or not _named_title(label)
                or any(node.get_text(strip=True) for node in card.select(_HIDDEN))):
            continue
        name = _name(label)
        names.add(name)
        if page.stale_if_error or not _usable(page.url):
            continue
        try:
            url = urljoin(page.url, anchor["href"])
            parts = urlsplit(url)
        except ValueError:
            continue
        if (not _usable(url) or parts.netloc != urlsplit(page.url).netloc
                or url.rstrip("/") == page.url.rstrip("/") or _name(parts.path.rstrip("/").split("/")[-1]) != name):
            continue
        year = _edition_year(label, parts.path, card, today)
        if not year:
            continue
        if discovery_rejection_reason(SearchResult(label, url, str(year), ""), current_year=today.year):
            continue
        links.setdefault(name, {})[(url.rstrip("/"), year)] = (url, name, year)
    if len(names) < 2:
        return None
    return tuple(next(iter(options.values())) for options in links.values() if len(options) == 1)[:2]


def confirmed_catalogue_child(page: Page, url: str, name: str, year: int) -> bool:
    if (page.stale_if_error or page.source.layer != "discovery" or page.url.rstrip("/") != url.rstrip("/")
            or _name(page.title) != name or set(_YEAR.findall(page.title)) - {str(year)}
            or page.title not in page.text or _AMBIGUOUS.search(page.text)):
        return False
    soup = BeautifulSoup(page.html, "html.parser")
    for heading in soup.select("h1,h2,h3,h4"):
        text = heading.get_text(" ", strip=True)
        if PROGRAMME_RE.search(text) and (_name(text) != name or set(_YEAR.findall(text)) - {str(year)}):
            return False
    ranges = _date_ranges(page.text)
    if len(ranges) != 1:
        return False
    start, end = ranges[0][:2]
    deadlines = _all_deadlines(page.text, start)
    today = current_date(page.fetched_at)
    if (not year == start.year == end.year or len(deadlines) != 1
            or not today <= deadlines[0][0] <= start or not today < start <= end):
        return False
    events = _jsonld_events(page.html)
    return (len(events) <= 1 and _teaching_dates_agree(page, start, end)
            and all(not e["sessions"] and (e["start_date"], e["end_date"]) == (start, end) for e in events))
