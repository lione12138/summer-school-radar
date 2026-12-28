"""Verify same-edition relationships before reading individual facts."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events
from .models import Page
from .programme_scope import PROGRAMME_RE
from .urls import safe_external_url
from .utils import clean_space


_APPLICATION = re.compile(
    r"(?:apply|applications?|registration|how to apply)"
    r"(?: (?:costs?|fees?|terms|of|and|conditions|registration|information|instructions|process))*"
)
_YEAR = re.compile(r"\b20\d{2}\b")
_AMBIGUOUS = re.compile(r"\b(?:two|multiple|both|different|separate)\s+(?:tracks|sessions|cohorts)\b", re.I)


def _words(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def _usable(url: str) -> bool:
    if not safe_external_url(url):
        return False
    parts = urlsplit(url)
    return (parts.scheme == "https" and not parts.query and not parts.fragment
            and not parts.username and not parts.password and parts.port in (None, 443)
            and not re.search(r"[%\\]|//|(?:^|/)\.{1,2}(?:/|$)", parts.path))


def _edition(title: str, url: str) -> bool:
    name = _words(title)
    slug = _words(urlsplit(url).path.rstrip("/").split("/")[-1])
    # A bare "Summer School 2027" is not a distinctive name.
    remainder = _YEAR.sub("", PROGRAMME_RE.sub("", name))
    return (name == slug and len(_YEAR.findall(name)) == 1 and bool(PROGRAMME_RE.search(name))
            and bool(set(re.findall(r"[a-z]{2,}", remainder)) - {"the", "international", "annual"}))


def registered_single_page(page: Page) -> bool:
    """One fresh, explicitly registered programme, without linked documents."""
    source = page.source
    return bool(source.enabled and source.layer == "1" and source.source_type == "research_training_provider"
                and source.health_id and source.programme_key and not source.follow_links and not source.evidence_urls
                and not page.stale_if_error and page.url == source.url and page.html)


def visible_programme_html(page: Page, *, keep_navigation: bool = False) -> BeautifulSoup:
    """Keep links and their visible context together, excluding withdrawn or hidden material."""
    return _visible_content(BeautifulSoup(page.html, "html.parser"), keep_navigation=keep_navigation)


def _visible_content(soup: BeautifulSoup, *, keep_navigation: bool = False) -> BeautifulSoup:
    for node in soup.select("footer, script, style, template, noscript, del, s, [hidden], [aria-hidden=true]"):
        node.decompose()
    for node in soup.find_all(style=re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)):
        node.decompose()
    if not keep_navigation:
        for node in soup.select("nav"):
            node.decompose()
    return soup


def _links(page: Page, *, soup: BeautifulSoup | None = None):
    if soup is None:
        soup = visible_programme_html(page, keep_navigation=True)
    for a in soup.select("a[href]"):
        if a.find_parent("header"):
            continue
        try:
            target = urljoin(page.url, a["href"])
        except ValueError:
            continue
        if _usable(target) and urlsplit(target).netloc == urlsplit(page.url).netloc:
            yield target, _words(a.get_text(" ", strip=True))


def _peer(page: Page) -> str:
    """Only a direct named parent and a single labelled application child."""
    if page.stale_if_error or page.source.layer != "discovery" or not _usable(page.url):
        return ""
    root = page.url.rstrip("/") + "/"
    targets = {}
    if _edition(page.title, page.url):
        for url, label in _links(page):
            if (url.startswith(root) and _APPLICATION.fullmatch(_words(url[len(root):]))
                    and _APPLICATION.fullmatch(label)):
                targets[url.rstrip("/")] = url
    elif _APPLICATION.fullmatch(_words(page.title)):
        for url, label in _links(page):
            prefix = url.rstrip("/") + "/"
            if (root.startswith(prefix) and _APPLICATION.fullmatch(_words(root[len(prefix):]))
                    and _edition(label, url)):
                targets[url.rstrip("/")] = url
    return next(iter(targets.values())) if len(targets) == 1 else ""


def _unambiguous(page: Page, *, confirmed_heading: str = "") -> bool:
    if (_AMBIGUOUS.search(page.text) or len(_jsonld_events(page.html)) > 1
            or len(_date_ranges(page.text)) > 1 or len(_all_deadlines(page.text)) > 1):
        return False
    # Dates in application prose can belong to the previous calendar year.
    # A different edition in a programme/call heading is a contradiction.
    years = _YEAR.findall(_words(urlsplit(page.url).path))
    if len(years) != 1:
        return False
    soup = BeautifulSoup(page.html, "html.parser")
    for heading in soup.select("h1,h2,h3,h4"):
        text = clean_space(heading.get_text(" "))
        if confirmed_heading and text == confirmed_heading:
            continue
        if text not in page.text or not (PROGRAMME_RE.search(text) or "application" in text.casefold()):
            continue
        if any(year != years[0] for year in _YEAR.findall(text)):
            return False
        if (PROGRAMME_RE.search(text) and _YEAR.search(text)
                and _words(text) not in _words(urlsplit(page.url).path)):
            return False
    return True


def _teaching_dates_agree(page: Page, start, end) -> bool:
    """A labelled sidebar date can veto a join, never authorize one."""
    soup = BeautifulSoup(page.html, "html.parser")
    for label in soup.select("strong,dt,th"):
        name = clean_space(label.get_text(" ")).rstrip(":")
        if not re.fullmatch(r"(?:(?:summer|winter|spring|autumn|training) school|course|program(?:me)?)(?: dates)?", name, re.I):
            continue
        if label.find_parent(["header", "footer", "nav"]):
            continue
        # Only the next nonempty text node may belong to this label.
        value = next((s for s in label.next_elements
                      if isinstance(s, str) and s.strip() and label not in s.parents), "")
        for first, last, _ in _date_ranges(clean_space(value or "")[:64]):
            if (first, last) != (start, end):
                return False
    return True


_ROLES = {
    "dates": r"(?:(?:important|key|course|school|programme|program|teaching) )?dates(?: and deadlines)?|schedule",
    "fees": r"(?:(?:registration|participation|course|tuition|programme|program) )?(?:fees?|costs?)|tuition",
    "funding": r"funding|financial (?:support|aid|assistance)|(?:travel )?grants?|scholarships?|funding and scholarships",
    "eligibility": r"eligibility(?: criteria| requirements)?|who (?:can|may) apply|requirements|eligible participants",
    "faq": r"faqs?|frequently asked questions",
}


def _role(name: str, edition: str = "") -> str:
    label = _words(name)
    if edition:
        label = label.removeprefix(edition + " ").removesuffix(" " + edition)
    return next((key for key, pattern in _ROLES.items() if re.fullmatch(pattern, label)), "")


def child_targets(parent: Page) -> dict[str, str]:
    """An ambiguous direct link also blocks the FAQ fallback for that role."""
    if (parent.source.layer != "discovery" or parent.stale_if_error or not _usable(parent.url)
            or not _edition(parent.title, parent.url) or not _unambiguous(parent)):
        return {}
    prefix = parent.url.rstrip("/") + "/"
    targets = {}
    for url, label in _links(parent):
        if not url.startswith(prefix):
            continue
        segment = url[len(prefix):].rstrip("/")
        if "/" in segment:
            continue
        role = _role(segment.removesuffix(".html"))
        if role and role == _role(label, _words(parent.title)):
            urls = targets.setdefault(role, {})
            urls[url.rstrip("/")] = url
    return {key: next(iter(values.values())) if len(values) == 1 else "" for key, values in targets.items()}


def confirmed_child(parent: Page, child: Page, role: str) -> bool:
    name = _words(parent.title)
    matches_role = (_peer(child).rstrip("/") == parent.url.rstrip("/") if role == "application"
                    else _role(child.title, name) == role)
    if (child.source.layer != "discovery" or child.stale_if_error or not _usable(child.url)
            or not child.text or not matches_role
            or not _unambiguous(child, confirmed_heading=child.title)):
        return False
    links = list(_links(child))
    if not any(url.rstrip("/") == parent.url.rstrip("/") and label == name for url, label in links):
        return False
    soup = BeautifulSoup(child.html, "html.parser")
    hidden = soup.select('[hidden], [aria-hidden="true"], del, s')
    hidden.extend(soup.find_all(style=re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)))
    for block in hidden:
        text = clean_space(block.get_text(" "))
        if len(text) >= 3 and text in child.text:
            return False
    # A current directory may still contain last year's terms. Only a clearly
    # stated application cutoff can belong to the preceding calendar year.
    year = _YEAR.search(name)[0]
    body = child.text
    for cutoff, quote in _all_deadlines(body):
        if cutoff.year == int(year) - 1:
            body = body.replace(quote, "", 1)
    if any(y != year for y in _YEAR.findall(body)):
        return False
    rest = _words(body).replace(name, "")
    if PROGRAMME_RE.search(rest) or re.search(r"\b(?:session|track|cohort)\s+(?:[ab12]|one|two)\b", rest):
        return False
    return not any(PROGRAMME_RE.search(label) and _YEAR.search(label) and label != name for _, label in links)
