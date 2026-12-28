"""Distinguish short-course credits and the host's name from degree recruitment."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _safe_parse_date, _WEEKDAYS
from .financial_evidence import FREE_WITH_OWN_COSTS
from .models import Page
from .urls import safe_external_url
from .utils import clean_space


_CREDIT = re.compile(r"\bThis course may be validated for \d+(?:\.\d+)? ECTS credits in the "
                     r"doctoral program(?:me)? of [^.!?]{2,80} after acceptance by the corresponding institution\.", re.I)
_NETWORK = re.compile(r"\bWelcome to the website of ((?:[A-Z][\w-]+ )?Doctoral Programme in "
                      r"[\w &-]{4,90} \(([A-Z]{3,12})\))\.")
_ENROLMENT = re.compile(r"\b(?:Be currently enrolled in a doctoral programme|"
                        r"PhD students enrolled in doctoral programs?(?= of the [^.!?]{4,190}"
                        r" are exempt from the payment of the tuition fees\.))\b", re.I)
_SPONSOR = re.compile(r"\bfinancially supported by [^.!?]{3,80} and by the Doctoral Programme in "
                      r"[A-Z][\w ]{3,90} of the University of [A-Z][\w ]{2,55}\s*\.")


def _school_context(page: Page, span: str) -> tuple[str, dict]:
    """Only remove degree mentions with a known non-recruitment role."""
    from .edition_links import visible_programme_html

    body = visible_programme_html(page)
    visible = clean_space(body.get_text(" "))
    names = [clean_space(h.get_text(" ")) for h in body.select("h1")]
    school = re.compile(r"\b(?:summer|winter|spring|autumn) school\b", re.I)
    if span not in visible or not (school.search(page.title) or any(
        school.search(name) or (len(name) > 8 and f"Summer School {name}" in visible) for name in names
    )):
        return page.text, {}
    scope = _ENROLMENT.sub("", _SPONSOR.sub("", page.text))
    # A menu item can be the only reference to a doctoral programme.
    if re.search(r"\bdoctoral program(?:me)?\b", scope, re.I):
        doc = BeautifulSoup(page.html, "html.parser")
        for link in doc.select("nav a, footer a"):
            label = clean_space(link.get_text(" "))
            if (re.fullmatch(r"(?:[A-Z]{2,10} )?Doctoral Program(?:me)?", label)
                    and label not in visible and scope.count(label) == 1):
                scope = scope.replace(label, "")
    if scope == page.text:
        return page.text, {}
    facts = {}
    # An online discount is not a price for attending the residential school.
    prices = set(re.findall(r"\bTuition fees: \d+€ for on campus attendance \d+€ for online attendance", visible))
    if len(prices) > 1:
        return page.text, {}
    if len(prices) == 1 and (quote := next(iter(prices))) in page.text:
        rate = quote.removeprefix("Tuition fees: ").split(" for ", 1)[0]
        facts.update(fee=rate + " for on campus attendance", fee_evidence=quote)
        venue = re.search(r"\bThe School will take place in a residential form at ([^.,;]{3,95}, "
                          r"\d+ [Kk]m from [\w -]{2,48})(?=,|\.)", visible)
        if venue and venue[0] in page.text:
            facts.update(location=venue[1].strip(), mode="hybrid", mode_evidence=quote)
        host = re.search(r"\bSummer School [^.!?]{3,110} is organized by the (University of [\w -]+?) "
                         r"in collaboration with the [^,.]{3,90},", visible)
        if host and host[0] in page.text:
            facts["organizer"] = host[1]
    return scope, facts


def degree_context(page: Page) -> tuple[str, dict]:
    """Return text for the exclusion check only. Keep all candidate evidence verbatim."""
    text = page.text
    unchanged = text, {}
    if (not page.source.programme_key or page.source.layer not in {"1", "1.5"}
            or page.source.source_type != "research_training_provider" or page.stale_if_error
            or page.url != page.source.url or len(periods := _date_ranges(text)) != 1):
        return unchanged
    start, _, span = periods[0]
    if page.source.health_id and not page.source.follow_links and not page.source.evidence_urls:
        scope, facts = _school_context(page, span)
        if scope != text:
            return scope, facts
    if "For full consideration" in text:
        from .cohort_cutoff import undergraduate_context
        if facts := undergraduate_context(page, periods[0]):
            return facts
    deadlines = _all_deadlines(text, start)
    if len(deadlines) != 1 or deadlines[0][0] > start:
        return unchanged
    deadline, quote = deadlines[0]
    if _CREDIT.search(text) and re.search(r"\b(?:summer|winter|spring|autumn) school\b", page.title, re.I):
        errors = []
        weekday = re.search(r"\b(" + "|".join(_WEEKDAYS) + r"),? (\d{1,2} \w+,? 20\d\d)\b", quote, re.I)
        if (weekday and _safe_parse_date(weekday[2]) == deadline
                and weekday[1].casefold() != _WEEKDAYS[deadline.weekday()]):
            errors.append("The weekday and date disagree in the registration deadline.")
        return _CREDIT.sub("", text), {"source_conflicts": errors}

    # The same acronym must identify the network and its numbered school.
    # Suppress the host label only in the introduction, never in a second call.
    host = _NETWORK.search(text)
    if (not host or not quote.lower().startswith("application deadline for both calls")
            or not re.search(r"\bcall for applications for doctoral students wishing to attend the "
                             r"(?:summer|winter|spring|autumn) school\b", text, re.I)
            or not re.search(r"\bcall for workshop proposals\b", text, re.I)
            or re.search(r"\b(?:admissions?|enrol(?:lment|ment)|apply for a degree|closed|"
                         r"postponed|canceled|cancelled|online|hybrid|remote|virtual)\b", text, re.I)):
        return unchanged
    name, acronym = host.groups()
    school = re.search(
        rf"\bThe (\d+(?:st|nd|rd|th) {acronym} (?:Summer|Winter|Spring|Autumn) School) "
        rf"for (doctoral students in [^.,]{{4,100}}) ?, [^.?!]{{0,125}}will take place in "
        rf"([\w '-]+, [\w '-]+), from {re.escape(span)} ?\. The [\w ]{{1,14}}School will be hosted by the ([^.]+)\.",
        text[host.end():],
    )
    forms = [urljoin(page.url, a['href']) for a in BeautifulSoup(page.html, "html.parser").select("a[href]")
             if clean_space(a.get_text(" ")).casefold() == "application form for doctoral students (pdf)"]
    if not school or len(forms) != 1 or not safe_external_url(forms[0]):
        return unchanged
    target = urlsplit(forms[0])
    if (target.scheme != "https" or target.netloc != urlsplit(page.url).netloc
            or not re.search(rf"(?<!\d){start.year}\.pdf$", target.path, re.I)):
        return unchanged
    facts = dict(title=school[1], eligibility=school[2], location=school[3], organizer=school[4],
                 mode="in-person", mode_evidence=school[0], application_link=forms[0])
    summary = re.search(r"\bThe theme of the 20\d{2} [\w ]{2,14}School is .{10,220}?\. "
                        r"The [\w ]{2,14}School will explore [^.]{20,280}\.", text)
    if summary and str(start.year) in summary[0]:
        facts.update(summary=summary[0], topic_text=summary[0])
    # An expectation of future support and external funding suggestions are
    # not participant grants. Keep explicit self-paid expenses together.
    costs = FREE_WITH_OWN_COSTS.search(text)
    if costs:
        facts.update(fee="no participation fee", fee_evidence=costs[0],
                     funding_available=None, funding_type=[], funding_evidence=costs[0], funding_scope="")
    return text[:host.end()].replace(name, acronym) + text[host.end():], facts
