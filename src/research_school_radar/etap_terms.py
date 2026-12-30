"""Campus and payment evidence on registered, dated NSF research calls."""
from __future__ import annotations

from datetime import date
import re
from urllib.parse import urlsplit

from .date_extraction import _all_deadlines, _jsonld_events, _safe_parse_date
from .edition_links import registered_single_page
from .financial_evidence import RESIDENTIAL_STIPEND
from .models import Page
from .programme_scope import research_cohort_evidence
from .utils import clean_space


_DOLLARS = r"\$([1-9]\d{0,2}(?:,\d{3}){1,2}|[1-9]\d{0,6})"


def _residential(text, start, end, period, host, cutoff):
    # The campus, duration, payment schedule and the later presentation must
    # describe the same placement. The final payment is not a summer advance.
    weeks, remainder = divmod((end - start).days + 1, 7)
    label = f"{weeks}-week summer"
    offer = re.search(
        rf"\bParticipating undergraduate researchers will receive a total stipend of {_DOLLARS}: "
        rf"{_DOLLARS} will be paid in two monthly installments at the end of {start:%B} \({_DOLLARS}\) "
        rf"and the end of {end:%B} \({_DOLLARS}\), and the remaining {_DOLLARS} after attending ([A-Z]+)\.", text,
    )
    stay = re.search(
        rf"\bDuring the {label} session, all travel to and from {host} will be covered, "
        r"on-campus housing will be provided, and undergraduates will also receive a \$\d+/week meal allowance\.", text,
    )
    due = re.findall(r"All applications completed by ([A-Z][a-z]+ \d{1,2}, 20\d\d) will be given full consideration\.", text)
    if (not offer or not stay or remainder or len(due) != 1 or _safe_parse_date(due[0]) != cutoff
            or f"{host} is hosting a fully-funded {label} REU from {period} during which undergraduates" not in text
            or not re.search(rf"will return to {host} in [A-Z][a-z]+ to present their research at [^.]+ \({offer[6]}\)\.", text)):
        return {}
    total, summer, first, second, final = (int(x.replace(",", "")) for x in offer.groups()[:5])
    if first + second != summer or total != summer + final or stay.start() != offer.end() + 1:
        return {}
    return dict(organizer=host, location=host, mode_evidence=stay[0], funding_evidence=text[offer.start():stay.end()],
                funding_type=["stipend", "travel grant", "accommodation support", "meal support"])


def _campus(text, start, period, host, cutoff):
    location = re.search(rf"((?:[A-Z][a-z]+ ){{{len(host)-1}}}University) \({host}\) in ([\w -]+, [A-Z][a-z]+), "
                         r"has been a Research Experiences for Undergraduates site", text)
    call = re.findall(rf"Our Summer {start.year} Application Opens [A-Z][a-z]+ \d+ and Closes ([A-Z][a-z]+ \d+)\.", text)
    mode = re.search(rf"\bOur program is in person and runs from early {start:%B} through early [A-Z][a-z]+\.", text)
    offer = RESIDENTIAL_STIPEND.search(text)
    if (not location or not mode or not offer or len(call) != 1 or _safe_parse_date(f"{call[0]}, {start.year}") != cutoff
            or offer[1] != host or "".join(word[0] for word in location[1].split()) != host
            or f"Students will be enrolled at {location[1]}" not in text
            or not re.search(rf"Program Dates {re.escape(period)} [^.]+ REU Locations {host} [^.]+ "
                             rf"at several locations across {re.escape(location[2])}\.", text)):
        return {}
    return dict(organizer=location[1], location=location[2], mode_evidence=mode[0], funding_evidence=offer[0],
                funding_type=["stipend", "travel grant", "accommodation support"])


def etap_terms(page: Page, soup, text: str, period: tuple[date, date, str]) -> dict:
    start, end, span = period
    site = urlsplit(page.url)
    host = re.search(r"(?:^|\.)([a-z]{2,8})\.edu$", site.hostname or "")
    if (site.scheme != "https" or not host or not registered_single_page(page) or not research_cohort_evidence(text)
            or _jsonld_events(page.html) or start.year != end.year or text.count(span) != 1
            or text.lower().count("total stipend") != 1
            or re.search(r"\b(?:hybrid|virtual|online[- ]only|online program|remote\b(?! sensing)|cancelled|"
                         r"postponed|no longer|(?:stipends?|housing|funding) (?:is |are )?(?:may|not|subject to|"
                         r"competitive|limited)|(?:competitive|limited|conditional) (?:stipends?|funding))\b", text, re.I)):
        return {}
    deadlines = _all_deadlines(text, start)
    links = [a for a in soup.select("a[href]") if a["href"].startswith("https://etap.nsf.gov/award/")]
    if (len(deadlines) != 1 or not deadlines[0][0] < start or len(links) != 1
            or not re.fullmatch(r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+/?", links[0]["href"])
            or links[0].has_attr("disabled") or links[0].get("aria-disabled") == "true"
            or links[0].find_parent(attrs={"aria-disabled": "true"})
            or not re.fullmatch(r"Click here to Apply through NSF ETAP System|[\w -]+ REU [–-] NSF Education and Training Application",
                                clean_space(links[0].get_text(" ")))):
        return {}
    campus = host[1].upper()
    terms = (_residential(text, start, end, span, campus, deadlines[0][0])
             or _campus(text, start, span, campus, deadlines[0][0]))
    if not terms or any(terms[k] not in page.text for k in terms if k.endswith(("evidence", "scope"))):
        return {}
    return dict(terms, application_link=links[0]["href"], mode="in-person", funding_available=True)
