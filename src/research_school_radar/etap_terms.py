"""Campus and payment evidence on registered, dated NSF research calls."""
from __future__ import annotations

from datetime import date
import re
from urllib.parse import urlsplit

from .date_extraction import _NAMED_DATE, _all_deadlines, _jsonld_events, _safe_parse_date
from .edition_links import registered_single_page, visible_programme_html
from .financial_evidence import PACKAGE_CONFLICT, RESIDENTIAL_STIPEND
from .models import Page
from .programme_scope import research_cohort_evidence
from .stipend_terms import RESIDENTIAL_OFFER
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


def _opportunity_link(soup):
    links = [a for a in soup.select("a[href]") if a["href"].startswith("https://etap.nsf.gov/award/")]
    if (len(links) == 1 and re.fullmatch(r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+/?", links[0]["href"])
            and not links[0].has_attr("disabled") and links[0].get("aria-disabled") != "true"
            and not links[0].find_parent(attrs={"aria-disabled": "true"})):
        return links[0]
    return None


def residential_eligibility(page: Page, period) -> tuple[str, dict] | None:
    """Distinguish enrolment exceptions in a student checklist from a second degree offer."""
    start, end, span = period
    if (not registered_single_page(page) or _jsonld_events(page.html) or start.year != end.year
            or not research_cohort_evidence(page.text)):
        return None
    soup = visible_programme_html(page)
    text = clean_space(soup.get_text(" "))
    link = _opportunity_link(soup)
    if (not link or not re.fullmatch(r"You can apply for the program via NSF's ETAP site here ?\.?",
                                     clean_space(link.parent.get_text(" ")))
            or len(soup.select("h1")) != 1 or f"Program Dates: {span}" not in text
            or "REU" not in (title := clean_space(soup.h1.get_text(" "))) or title not in page.title):
        return None
    criteria = [clean_space(node.get_text(" ")) for node in soup.select("ul")
                if clean_space(node.get_text(" ")).startswith("Must be 18 years")]
    if len(criteria) != 1 or criteria[0] not in page.text or "undergraduate enrolled" not in criteria[0]:
        return None
    audience = criteria[0]
    enrolment = re.search(
        r"Students enrolled in combined bachelor's/master's degree programs are still eligible\. "
        r"Students enrolled in master's degree programs at non-US colleges and universities "
        r"will be considered on a case-by-case basis\.", audience,
    )
    # Only remove the two checked sentences for the exclusion test. The full
    # eligibility quotation, including exceptions, stays with the record.
    if (not enrolment or page.text.count(enrolment[0]) != 1 or "US permanent resident" not in audience
            or not all(f"({d:%B} {d.day}, {d.year})" in audience for d in (start, end))):
        return None
    stay = RESIDENTIAL_OFFER.search(text)
    if not stay:
        return None
    exception = re.match(
        r" The student must be available for the entire (\d+) weeks of the program\. "
        rf"Virtual internship options can be arranged if the student is unable to travel to {re.escape(stay[1])} "
        r"due to [^.]{1,80}\.", text[stay.end():],
    )
    cutoffs = _all_deadlines(text, start)
    # A housing, funding or referee deadline can also contain "Application
    # Deadline". Accept only the student timeline following the portal opening.
    timeline = re.search(rf"\bApplication Portal Opens: ({_NAMED_DATE}) "
                         rf"(Application Deadline: ({_NAMED_DATE}) at \d{{1,2}}:[0-5]\d [AP]M [A-Z]{{2,5}})\.", text)
    if (not exception or int(exception[1]) * 7 - (end - start).days not in (1, 2, 3)
            or not timeline or timeline[0] not in page.text or PACKAGE_CONFLICT.search(text)
            or not (opened := _safe_parse_date(timeline[1])) or len(cutoffs) != 1
            or not opened < cutoffs[0][0] < start or _safe_parse_date(timeline[3]) != cutoffs[0][0]
            or text.lower().count("application deadline:") != 1
            or "application portal is live!" not in text or stay[0] + exception[0] not in page.text
            or re.search(r"\b(?:virtual|remote|hybrid|online|cancelled|canceled|closed|postponed|no longer|"
                         r"fees?|tuition|stipends?|not guaranteed|subject to funding)\b",
                         page.text.replace(stay[0] + exception[0], ""), re.I)):
        return None
    summary = re.search(rf"For {exception[1]} weeks these students will participate in [^.]*?research [^.]{{3,150}}\. "
                        r"Projects range from [^.]{4,150}\.", text)
    if not summary or summary[0] not in page.text:
        return None
    return page.text.replace(enrolment[0], ""), dict(
        title=title, eligibility=audience, target_level="undergraduate", summary=summary[0], application_link=link["href"],
        deadline=cutoffs[0][0], deadline_evidence=timeline[2], application_opens=opened, opening_evidence=timeline[0],
        location=stay[1], mode="hybrid", mode_evidence=stay[0] + exception[0], funding_available=True,
        funding_evidence=stay[0], funding_type=["housing", "travel support", "stipend", "meal support"],
    )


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
    link = _opportunity_link(soup)
    if (len(deadlines) != 1 or not deadlines[0][0] < start or not link
            or not re.fullmatch(r"Click here to Apply through NSF ETAP System|[\w -]+ REU [–-] NSF Education and Training Application",
                                clean_space(link.get_text(" ")))):
        return {}
    campus = host[1].upper()
    terms = (_residential(text, start, end, span, campus, deadlines[0][0])
             or _campus(text, start, span, campus, deadlines[0][0]))
    if not terms or any(terms[k] not in page.text for k in terms if k.endswith(("evidence", "scope"))):
        return {}
    return dict(terms, application_link=link["href"], mode="in-person", funding_available=True)
