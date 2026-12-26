"""One-hop recovery of programme leads and application evidence, without granting trust."""
import re
from dataclasses import replace
from itertools import zip_longest
from urllib.parse import urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events
from .discovery_catalogue import confirmed_catalogue_child
from .discovery_filter import _AGGREGATOR_HOSTS, _BLOCKED_HOSTS, _host_matches, discovery_url_key
from .discovery_input import fetch_discovery_page
from .extract import _applications_closed, _applications_not_open, _extract_title
from .models import Source
from .parse import has_programme_signal, looks_like_opportunity
from .urls import safe_external_url


def _school_name(page, title):
    # Some landing pages have a generic browser title and the actual school
    # name in a banner. Require the name in the visible text in either case.
    if page.source.layer != "discovery" or not re.search(r"\bschool\b", title, re.I):
        return ""
    if re.fullmatch(r"\w+ school(?: 20\d\d)?", title, re.I):
        match = re.match(r"(?:[A-Z][\w'&.-]* ){1,6}" + re.escape(title) + r"\b", page.text)
        return match[0] if match else ""
    return title if title in page.text else ""


def _application_url(parent, url):
    parts = urlsplit(url)
    return (
        parts.scheme == "https" and parts.netloc == urlsplit(parent).netloc
        and not parts.username and not parts.query
        and parts.path.rstrip("/").endswith("/how-to-apply")
    )


def _target(page, href):
    try:
        return urldefrag(safe_external_url(urljoin(page.url, href)))[0]
    except ValueError:
        return ""


def _single_call(parent, result):
    """Only return self-contained instructions for the same, single school."""
    if not _application_url(parent.url, result.url):
        return None
    name = _school_name(parent, _extract_title(parent))
    if not name or name not in result.text:
        return None
    # Separate eligibility sections may share a deadline and even dates.
    # Do not let a first date range silently win over another track's rules.
    ranges = _date_ranges(result.text)
    if len(ranges) != 1 or len(_all_deadlines(result.text, ranges[0][0])) != 1:
        return None
    if len(re.findall(r"\bam I eligible\?", result.text, re.I)) > 1:
        return None
    if re.search(r"\b(?:two|multiple|both|different|separate) tracks\b", result.text, re.I):
        return None
    events = _jsonld_events(result.html)
    if len(events) > 1 or any(e["sessions"] or (e["start_date"], e["end_date"]) != ranges[0][:2] for e in events):
        return None
    # Never transplant fees, dates or eligibility from the referring page.
    result = replace(result, title=name)
    return result if _extract_title(result) == name else None


def recovery_links(page):
    """Only inspect explicit programme/official links on plausible lead pages."""
    if page.catalogue_links:
        if page.stale_if_error or page.source.layer != "discovery":
            return []
        return [target for target, _, _ in page.catalogue_links]
    host = (urlsplit(page.url).hostname or "").removeprefix("www.")
    if not looks_like_opportunity(page.text):
        return []
    title = _extract_title(page)
    named = has_programme_signal(title) and not _host_matches(host, _AGGREGATOR_HOSTS)
    if named and page.source.layer != "discovery":
        return []
    soup = BeautifulSoup(page.html, "html.parser")
    root = soup.find("article") or soup.find("main") or soup
    for element in root.select('nav, footer, aside, [role="navigation"], [role="complementary"]'):
        element.decompose()
    links = []
    school = _school_name(page, title) if named else ""
    for anchor in root.find_all("a", href=True):
        label = anchor.get_text(" ", strip=True).casefold()
        if school and label == "how to apply":
            url = _target(page, anchor["href"])
            if _application_url(page.url, url):
                links.append(url)
                school = ""  # At most one same-host attempt per announcement.
                if len(links) == 2:
                    break
            continue
        if named:
            # An institution may repost a partner's announcement under the
            # correct title. Require both a programme path and a local CTA.
            paragraph = anchor.find_parent("p")
            context = paragraph.get_text(" ", strip=True) if paragraph else label
            path = re.sub("[-_/]", " ", anchor["href"].split("?")[0])
            if not (has_programme_signal(path) and re.search(
                r"further information|registration|applications? open|official (?:website|programme)", context, re.I
            )):
                continue
        elif not (has_programme_signal(label) or any(term in label for term in (
            "official website", "official programme", "official program", "apply here",
            "application website", "visit website",
        ))):
            continue
        url = _target(page, anchor["href"])
        target = (urlsplit(url).hostname or "").removeprefix("www.") if url else ""
        if not target or target == host or _host_matches(target, _AGGREGATOR_HOSTS | _BLOCKED_HOSTS):
            continue
        if url not in links:
            links.append(url)
        if len(links) == 2:
            break
    return links


def recover_lead_pages(pages, *, limit=8, attempted_urls=(), unavailable=()):
    """Bounded serial fetch, public DNS/redirect checks, no recursive crawling."""
    seen = {discovery_url_key(urldefrag(url)[0]) for page in pages for url in (page.url, page.source.url)}
    seen.update(discovery_url_key(url) for url in attempted_urls)
    seen.update(unavailable)
    recovered, errors = [], []
    attempted = len(attempted_urls)
    def links(search):
        second_choices = []
        for page in pages:
            if (page.source.layer == "discovery") == search:
                urls = recovery_links(page)
                if urls:
                    yield page, urls[0]
                    second_choices.extend((page, url) for url in urls[1:])
        yield from second_choices

    # Share attempts across input streams, even when fixed registries already
    # supplied more than eight partner links. Failed requests consume a slot.
    for pair in zip_longest(links(True), links(False)):
        for entry in pair:
            if not entry:
                continue
            page, url = entry
            key = discovery_url_key(url)
            if key in seen:
                continue
            if attempted >= limit:
                return recovered, errors
            seen.add(key)
            attempted += 1
            source = Source(
                name="Discovery: official-link recovery", url=url, layer="discovery",
                region="global", source_type="search_result", notes=f"Lead: {page.url}",
            )
            try:
                if page.catalogue_links:
                    result = fetch_discovery_page(source, exact_path=True)
                    name, year = next((name, year) for target, name, year in page.catalogue_links if target == url)
                    if (not confirmed_catalogue_child(result, url, name, year)
                            or _applications_closed(result.text) or _applications_not_open(result.text)):
                        continue
                else:
                    result = fetch_discovery_page(source)
                if _application_url(page.url, url):
                    result = _single_call(page, result)
                    if result is None:
                        continue
                if looks_like_opportunity(result.text):
                    recovered.append(result)
            except Exception as exc:  # noqa: BLE001 - optional recovery must not abort a scan.
                errors.append(f"Official-link recovery {url}: {exc}")
    return recovered, errors
