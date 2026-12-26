"""Resolve an explicit society call through its year-specific school site.

Use the shared application budget for both documents. Only the visible
instructions page is the application URL. No form is fetched or submitted.
"""
from __future__ import annotations

from copy import deepcopy
import re
from urllib.parse import urljoin, urlsplit

from .date_extraction import _all_deadlines, _date_ranges, _NAMED_DATE, _safe_parse_date, application_opening
from .edition_links import _usable, visible_programme_html
from .evidence import record_origin
from .fee_extraction import _MEMBERSHIP_RATES, _fee_currency, _parse_amount
from .linked_application import _same_dates
from .models import Candidate, Page
from .run_date import current_date
from .utils import clean_space


_TITLE = re.compile(r"([A-Za-z]{3,20}) ((?:Summer|Winter|Spring|Autumn) School) (20\d\d)"
                    r"(?:: applications are now open)?", re.I)
_NOTICE = re.compile(r"(?:All )?details and the application form are on the (?:school )?website:(?:\s*(https://\S+))?", re.I)


def _links(soup, page, labels):
    try:
        return {urljoin(page.url, a["href"]) for a in soup.select("a[href]")
                if clean_space(a.get_text(" ")).casefold() in labels}
    except ValueError:
        return set()


def portal_notice(page: Page, row: Candidate) -> tuple[str, str] | None:
    """A visible referral must match the link, publisher, school name and year."""
    if (not row.start_date or not row.deadline or not row.end_date or row.application_link != page.url
            or not _usable(page.url)
            or not (title := _TITLE.fullmatch(page.title)) or not (notice := _NOTICE.search(page.text))
            or title[1].lower() != urlsplit(page.url).hostname.removeprefix("www.").split(".")[0]):
        return None
    url = notice[1] or ""
    rejected = ("", "")
    if (page.stale_if_error or page.source.layer != "discovery" or not _usable(url)
            or page.source.url.rstrip("/") != page.url.rstrip("/") or row.title != page.title
            or row.deadline_status != "open" or row.deadline > row.start_date
            or row.start_date.year != int(title[3]) or not _same_dates(page, row)
            or len(_NOTICE.findall(page.text)) != 1 or urlsplit(url).path not in {"", "/"}
            or {d for d, _ in _all_deadlines(page.text, row.start_date)} != {row.deadline}):
        return rejected
    stem = (title[1] + title[2].replace(" ", "")).lower()
    label, _, host = urlsplit(url).hostname.partition(".")
    if "." not in host or label not in {stem + title[3], stem + title[3][-2:]}:
        return rejected
    soup = visible_programme_html(page)
    targets = [a["href"] for a in soup.select("p a[href]")
               if clean_space(a.parent.get_text(" ")) == notice[0] and a.get_text(strip=True) == url]
    return (url, notice[0]) if targets == [url] else rejected


def application_path(home: Page, row: Candidate) -> str:
    title = row.title.split(":")[0]
    if (home.stale_if_error or home.source.layer != "discovery" or home.title != title
            or not home.text.startswith(title + " ") or not _same_dates(home, row)
            or re.search(r"\b(?:online only|fully online|hybrid|cancelled|postponed|sold out)\b", home.text, re.I)
            or any(d != row.deadline for d, _ in _all_deadlines(home.text, row.start_date))):
        return ""
    soup = visible_programme_html(home, keep_navigation=True)
    # A dedicated site can still carry a previous venue. Require a city
    # and country in the date heading consistent with the announcement.
    date_label = _date_ranges(home.text)[0][2]
    places = [clean_space(h.get_text(" ")).partition("|")[0].strip()
              for h in soup.select("h2") if date_label in clean_space(h.get_text(" "))]
    if len(places) != 1 or "," not in places[0] or not row.location.endswith(places[0]):
        return ""
    links = _links(soup, home, {"application", "apply", "how to apply"})
    if len(links) != 1:
        return ""
    target = links.pop()
    if (_usable(target) and urlsplit(target).netloc == urlsplit(home.url).netloc
            and urlsplit(target).path.strip("/")):
        return target
    return ""


def _matching_rates(row: Candidate, text: str) -> bool:
    """The member rate, public rate and payment date must all agree."""
    rates = _MEMBERSHIP_RATES.fullmatch(row.fee_evidence)
    if (not rates or not row.fee_eur or _fee_currency(rates[1]) != "EUR" or _fee_currency(rates[3]) != "EUR"
            or _parse_amount(re.sub(r"[^\d,.]", "", rates[3])) != row.fee_eur):
        return False
    prices = re.findall(r"Registration fees Members ([\d.,]+)\s*€ Non-members ([\d.,]+)\s*€", text, re.I)
    due = re.findall(rf"\bpayment deadline: ({_NAMED_DATE})", text, re.I)
    if (len(prices) != 1 or len(due) != 1 or _safe_parse_date(due[0]) != _safe_parse_date(rates[5])
            or len(re.findall(r"[€$£]|\b(?:EUR|USD|GBP)\b", text, re.I)) != 2):
        return False
    return all(_parse_amount(value) == _parse_amount(re.sub(r"[^\d,.]", "", quoted))
               for value, quoted in zip(prices[0], (rates[1], rates[3])))


def confirm_portal(row: Candidate, notice: str, home: Page, instructions: Page) -> Candidate | None:
    text = instructions.text
    opening = application_opening(text, row.deadline)
    if (instructions.stale_if_error or instructions.source.layer != "discovery" or not opening
            or opening[0] > current_date() or not _same_dates(instructions, row, optional=True)
            or instructions.title.casefold() != "application - " + urlsplit(home.url).hostname.split(".")[0]
            or not _matching_rates(row, text) or re.search(
                r"\b(?:online only|fully online|hybrid|cancelled|postponed|sold out|waivers?|scholarships?)\b", text, re.I)):
        return None
    dates = _all_deadlines(re.sub(r"\bpayment deadline:", "payment due:", text, flags=re.I), row.start_date)
    if len(dates) != 1 or dates[0][0] != row.deadline:
        return None
    soup = visible_programme_html(instructions, keep_navigation=True)
    if {link.rstrip("/") for link in _links(soup, instructions, {"home"})} != {home.url.rstrip("/")}:
        return None
    anchors = [a for a in soup.select("p a[href]") if re.search(r"\bsubmit\b", a.parent.get_text(" "), re.I)]
    if len(anchors) != 1:
        return None
    anchor = anchors[0]
    quote = clean_space(anchor.parent.get_text(" "))
    if (not _usable(anchor["href"]) or not urlsplit(anchor["href"]).path.strip("/")
            or urlsplit(anchor["href"]).hostname not in {"forms.gle", "docs.google.com", urlsplit(home.url).hostname}
            or anchor.get_text(strip=True) != anchor["href"] or quote not in text or len(quote) > 360
            or not re.search(r"\bapplication\b", quote, re.I)):
        return None
    result = deepcopy(row)
    result.title = home.title
    # The publisher's domain, the edition site and the named member rate
    # must all identify the same association. A venue alone proves no role.
    society = home.title.split()[0]
    if not result.organizer and f"for {society} members" in row.fee_evidence:
        result.organizer = society
    # Do not keep a relative publication-day claim in an evergreen summary.
    if 'as of today' in row.summary.casefold():
        theme = re.search(r"\bThis year['’]s theme is [^.]{8,260}\. [^.]{50,300}\.", row.summary)
        if theme:
            result.summary = theme[0]
    result.application_link = instructions.url
    result.discovery_verified = False
    schedule = _date_ranges(home.text)[0][2]
    for field, url, excerpt in (
        ("deadline", row.source_url, row.deadline_evidence),
        ("duration", row.source_url, row.duration_evidence),
        ("fee", row.source_url, row.fee_evidence),
        ("application_notice", row.source_url, notice),
        ("application_overview", home.url, home.text.partition(schedule)[0] + schedule),
        ("application_link", instructions.url, quote),
    ):
        record_origin(result, field, url)
        result.evidence_excerpts[field] = excerpt
    return result
