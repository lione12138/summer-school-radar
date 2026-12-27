"""Verify a school subsite's explicit referral to its university course catalogue."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
import re
from urllib.parse import urlsplit

from .date_extraction import _all_deadlines, _date_ranges, _DATED_OPENING, application_opening
from .edition_links import _unambiguous, _usable, visible_programme_html
from .evidence import document_key, record_origin
from .fee_extraction import _fee_currency, _parse_amount
from .linked_application import _same_dates
from .models import Candidate, Page
from .run_date import current_date
from .urls import safe_external_url
from .utils import clean_space


@dataclass(frozen=True)
class Referral:
    url: str
    notice: str
    title: str
    location: str
    institution: str = ""


_NOTICE = re.compile(r"\bapply through the (University of ([\w'’ -]{2,60}?)) web(?:page|site)\b", re.I)
_SEASON = r"(?:summer|winter|spring|autumn)-school"
_TUITION = re.compile(r"\btuition f\s*ees?:\s*(?:€\s*([\d.,]+)|([\d.,]+)\s*€)", re.I)
_SUBMIT = re.compile(r"\bApplication (?:has to|must) be submitted via [\w -]{2,35} portal\b", re.I)


def _label(node) -> str:
    return clean_space(node.get_text(" "))


def _campus(url: str) -> str:
    return urlsplit(url).hostname.removeprefix("www.")


def university_referral(page: Page, row: Candidate) -> Referral | None:
    """None means unrelated. A broken explicit referral cannot fall back to the announcement."""
    if (row.application_link != page.url or not _NOTICE.search(page.text)
            or not re.search(r"\b(?:summer|winter|spring|autumn) school\b", page.title, re.I)):
        return None
    rejected = Referral("", "", "", "")
    if (page.stale_if_error or page.source.layer != "discovery" or not _usable(page.url)
            or page.source.url.rstrip("/") != page.url.rstrip("/") or row.title != page.title
            or not row.start_date or not row.end_date or not row.deadline or row.deadline > row.start_date
            or row.deadline_status != "open" or row.mode != "in-person"
            or not row.fee_eur or _fee_currency(row.fee) != "EUR"
            or not all(q and q in page.text for q in (row.duration_evidence, row.deadline_evidence, row.fee_evidence))
            or not _same_dates(page, row) or not _unambiguous(page, confirmed_heading=page.title)
            or [day for day, _ in _all_deadlines(page.text, row.start_date)] != [row.deadline]):
        return rejected
    soup = visible_programme_html(page)
    titles = [_label(h) for h in soup.select("h2") if _label(h) in page.text]
    if len(titles) != 1 or len(titles[0].split()) < 3 or [_label(h) for h in soup.select("h1")] != [page.title]:
        return rejected
    places = [line[len(row.duration_evidence):].strip(" ·|") for h in soup.select("strong,h3")
              if (line := _label(h)).startswith(row.duration_evidence) and line in page.text]
    if len(places) != 1 or not re.fullmatch(r"[^\d,;:]{2,55}, [^\d,;:]{2,48}", places[0]):
        return rejected
    links = {}
    for a in soup.select("a[href]"):
        notice = _label(a.parent)
        if (match := _NOTICE.fullmatch(notice)) and notice in page.text:
            if match[2].casefold() != places[0].split(",")[0].casefold() or not _label(a):
                return rejected
            links.setdefault(document_key(safe_external_url(a["href"])), notice)
        elif re.match(r"^(?:apply\b|application form\b)", _label(a), re.I):
            return rejected
    if len(links) != 1:
        return rejected
    url, notice = links.popitem()
    if not _usable(url) or not re.fullmatch(rf"/(?:[\w-]+/)*{_SEASON}s/[\w-]+/?", urlsplit(url).path):
        return rejected
    # A parent university host, never a peer, a bare suffix or a lookalike.
    host = _campus(url)
    if not re.fullmatch(r"[a-z][a-z0-9-]{3,62}\.(?:(?:ac|edu)\.)?[a-z]{2,6}", host) or not (
        _campus(page.url).endswith("." + host)
    ):
        return rejected
    start = page.text.find(page.title)
    end = page.text.find(notice) + len(notice)
    if not (0 <= start < end - len(notice) and end - start <= 480):
        return rejected
    return Referral(url, page.text[start:end], titles[0], places[0], _NOTICE.fullmatch(notice)[1])


def _reciprocal(soup, row: Candidate) -> bool:
    targets = {document_key(safe_external_url(a["href"])).rstrip("/") for a in soup.select("a[href]")
               if _label(a).casefold() == "dedicated website" or _label(a.parent).casefold().startswith("website ")}
    if len(targets) != 1 or not _usable(url := targets.pop()):
        return False
    # The catalogue may retain the short, dated edition path after the
    # subsite adds the school subject to its slug.
    return url == row.source_url.rstrip("/") or bool(
        re.search(rf"/{_SEASON}-{row.start_date.year}$", url) and row.source_url.startswith(url + "-")
    )


def _terms_agree(page: Page, row: Candidate) -> bool:
    text = page.text
    # Do not erase the refund section. Exclude only a range explicitly
    # qualifying cancellations, leaving other schedules and JSON-LD intact.
    for _, _, date_range in _date_ranges(text):
        text = re.sub(r"From " + re.escape(date_range) + r" (?:\(included\) )?(?=cancellations will be possible\b)",
                      "", text, flags=re.I)
    if (not _same_dates(replace(page, text=text), row)
            or [day for day, _ in _all_deadlines(text, row.start_date)] != [row.deadline]
            or re.search(r"\b(?:online.only|fully online|virtual|hybrid|cancelled|postponed|sold out|"
                         r"(?:participation|attendance|tuition|registration) is free)\b", text, re.I)):
        return False
    if _DATED_OPENING.search(text):
        opening = application_opening(text, row.deadline)
        if not opening or opening[0] > current_date() or row.application_opens and opening[0] != row.application_opens:
            return False
    prices = _TUITION.findall(text)
    rest = re.sub(r"\b[\d.,]+ euro cancellation fee\b", "", _TUITION.sub("", text), flags=re.I)
    return bool(prices and all(_parse_amount(a or b) == row.fee_eur for a, b in prices)
                and not re.search(r"[€$£]|\b(?:EUR|USD|GBP|euros?)\b", rest, re.I))


def _portal(soup, page: Page) -> str:
    routes = [a for a in soup.select("p a[href]") if _label(a).casefold().endswith(" portal")]
    if len(routes) != 1:
        return ""
    anchor = routes[0]
    route = _SUBMIT.match(_label(anchor.parent))
    if not route or route[0] not in page.text or not route[0].endswith(_label(anchor)):
        return ""
    parts = urlsplit(safe_external_url(anchor["href"]))
    host = _campus(page.url)
    if (parts.scheme != "https" or parts.username is not None or parts.port not in (None, 443)
            or not parts.path.strip("/") or not (parts.hostname == host or parts.hostname.endswith("." + host))):
        return ""
    # Never copy or request the student portal URL. It may contain a session ID.
    return route[0]


def confirm_university_call(row: Candidate, parent: Page, referral: Referral, page: Page) -> Candidate | None:
    if (page.stale_if_error or page.source.layer != "discovery" or not _usable(page.url)
            or page.url.rstrip("/") != referral.url.rstrip("/") or page.title.casefold() != referral.title.casefold()
            or not _terms_agree(page, row)):
        return None
    soup = visible_programme_html(page)
    if ([_label(h) for h in soup.select("h1")] != [page.title] or not _reciprocal(soup, row)
            or not (route := _portal(soup, page))):
        return None
    period = _date_ranges(page.text)[0][2]
    deadline = _all_deadlines(page.text, row.start_date)[0][1]
    overview = re.search(re.escape(page.title) + r".{0,85}?Period: " + re.escape(period) + " " + re.escape(deadline),
                         page.text)
    city = referral.location.split(",")[0]
    if not overview or not re.search(r"\bon campus in " + re.escape(city) + r"[,\.]", page.text, re.I):
        return None
    result = deepcopy(row)
    result.location = referral.location
    result.application_link = page.url
    result.discovery_verified = False
    for field, owner, quote in (
        ("deadline", parent.url, row.deadline_evidence),
        ("duration", parent.url, row.duration_evidence),
        ("fee", parent.url, row.fee_evidence),
        ("location", parent.url, referral.location),
        ("application_institution", parent.url, referral.institution),
        ("application_notice", parent.url, referral.notice),
        ("application_overview", page.url, overview[0]),
        ("application_link", page.url, route),
    ):
        record_origin(result, field, owner)
        result.evidence_excerpts[field] = quote
    for field, quote in (("eligibility", row.eligibility), ("mode", row.mode_evidence),
                         ("funding", row.funding_evidence)):
        if quote and quote in parent.text:
            record_origin(result, field, parent.url)
            result.evidence_excerpts[field] = quote
    # A named coordinator is a separate role. Never promote the portal,
    # a sponsor or a faculty affiliation to organizer.
    credits = [_label(p) for p in soup.select("p") if _label(p).startswith("Coordinator ")]
    if len(credits) == 1 and (credit := re.match(
        r"Coordinator (?:Prof|Dr)\. ([A-ZÀ-Þ][\w'’-]+(?: [A-ZÀ-Þ][\w'’-]+){1,4})(?= \S+@|$)", credits[0],
    )) and credit[0] in page.text and credit[1] in parent.text:
        result.evidence_excerpts["coordinator"] = credit[0]
        record_origin(result, "coordinator", page.url)
    return result
