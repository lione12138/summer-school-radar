"""Distinguish short-course credits and the host's name from degree recruitment."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _NAMED_DATE, _safe_parse_date, _WEEKDAYS
from .financial_evidence import FREE_WITH_OWN_COSTS
from .financial_evidence import STUDENT_RATES, verified_student_rates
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


def _discounted_course(page: Page, visible: str) -> tuple[str, dict]:
    """Keep the regular price and both student restrictions in one literal quote."""
    quotes = {m[0] for m in STUDENT_RATES.finditer(visible)}
    if len(quotes) != 1:
        return page.text, {}
    quote = verified_student_rates(quotes.pop())
    if (not quote or quote[0] not in page.text
            or re.search(r"[€$£]|\b(?:EUR|USD|GBP)\b", page.text.replace(quote[0], ""))):
        return page.text, {}
    venue = re.search(
        r"\bLessons will be held in ([^\W\d_][\w' -]{1,65}), at [^.]{5,155}\. "
        r"The program(?:me)? will be activated also in distance learning mode(?: \([^)]+\))?\.", visible,
    )
    if not venue or venue[0] not in page.text or visible.count("Lessons will be held") != 1:
        return page.text, {}
    scope = page.text.replace(quote[0], quote[0].replace(quote[4], "", 1))
    return scope, dict(fee=quote[1], fee_evidence=quote[0], location=venue[1],
                       mode="hybrid", mode_evidence=venue[0])


def _course_notice(page: Page, body: BeautifulSoup, span: str) -> tuple[str, dict]:
    """A course notice can sit beside a separate list of links to other programmes."""
    headings = [h for h in body.select("h1, h2") if clean_space(h.get_text(" ")) == page.title]
    if len(headings) != 1 or not (section := headings[0].find_parent(["section", "article"])):
        return page.text, {}
    notice = clean_space(section.get_text(" "))
    schedule = notice[notice.find("Time: "):]
    if (not schedule.startswith(f"Time: {span} Course Focus:") or schedule not in page.text
            or not (price := re.search(r"\bFee: ([1-9]\d{1,4} (?:EUR|GBP|USD)) "
                                      rf"(Application Deadline: ({_NAMED_DATE}))\b", schedule))
            or page.text.count("Fee:") != 1 or not (deadline := _safe_parse_date(price[3]))
            or _all_deadlines(page.text.replace(span, "")) != [(deadline, price[2])]):
        return page.text, {}
    scope = page.text
    for menu in body.select("section"):
        if (menu is section or menu.select_one("p, h1, h2, form, time") or len(menu.select("li > a")) < 4):
            continue
        # Verify that this separate section contains only links. Never strip
        # recruitment text in the article, even when it repeats a menu item.
        label = clean_space(menu.get_text(" "))
        if (label and label == clean_space(" ".join(a.get_text(" ") for a in menu.select("li > a")))
                and label not in notice and scope.count(label) == 1):
            scope = scope.replace(label, "")
    return scope, dict(fee=price[1], fee_evidence=price[1], deadline=deadline, deadline_evidence=price[2],
                       attendance_unconfirmed=True,
                       summary=schedule[schedule.index("Course Focus:"):schedule.index("Fee:")].strip())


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
    if "supervised by tutors" in page.text and "discount" in page.text:
        return _discounted_course(page, visible)
    if "Course Focus:" in visible:
        return _course_notice(page, body, span)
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
        if "REU" in page.title and "degree programs" in text:
            from .etap_terms import residential_eligibility
            if result := residential_eligibility(page, periods[0]):
                return result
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
