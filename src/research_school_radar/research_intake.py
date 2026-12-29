"""Verify a fixed research cohort on one registered university programme page."""
from __future__ import annotations

from dataclasses import replace
from datetime import date
import re

from .attendance import _ADMIN
from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, _NAMED_DATE, _safe_parse_date, _WEEKDAY
from .edition_links import registered_single_page, visible_programme_html
from .fee_extraction import _PRICE, SUPPORTED_FEE_CURRENCIES
from .financial_evidence import AWARD_RESTRICTION
from .models import Candidate, Page
from .parse import is_excluded_programme
from .utils import clean_space


_NAME = re.compile(
    r"\b(?:summer(?:\+)? (?:research|bachelor|program(?:me)?)|undergraduate research|"
    r"research experiences? for undergraduates?|REU|scholars program(?:me)?)\b", re.I,
)
_EXCLUDED = re.compile(
    r"\b(?:company|corporate|industry|paid job|high[- ]school students|secondary[- ]school|semester program(?:me)?|"
    r"ph\.?d\.? (?:position|admission|studentship)|job opening|degree admission|"
    r"choose (?:their |your )?(?:own )?(?:start )?dates?|flexible dates?|tentative|postponed|cancell?ed|"
    r"online[- ]only|(?:fully|entirely) online|remote(?:ly)?|virtual(?:ly)?|hybrid|"
    r"(?:applications?|registration|submissions?|enrolment)(?: period)? "
    r"(?:(?:are|is|now|have|has|been|already|officially) ){0,5}(?:closed|suspended|ended|no longer accepted)|"
    r"(?:places|seats|slots|positions) (?:have been |are )?(?:filled|taken)|fully booked|sold out|"
    r"no longer accepting|"
    r"(?:track|session|cohort) (?:[a-z]|\d{1,2}))\b", re.I,
)
# Require a task, assignment or specific research supervision. Navigation labels
# such as "faculty", "projects", "research areas" cannot establish a cohort.
_PROJECT = re.compile(
    r"\b(?:intensive research project at a participating laboratory|"
    r"research-based studies in assigned research groups|"
    r"conduct research in (?:their|state-of-the-art) labs|"
    r"conduct research full[- ]time and in person|"
    r"work directly under [\w -]{0,35}faculty guidance to participate in a research project|"
    r"will join (?:a faculty[’']s laboratory|the laboratory of a scientist)|"
    r"working on a research project in one of [\w -]{2,50}research groups|"
    r"matched with a faculty member [\w -]{2,85}to work on a research project|"
    r"(?:students|participants|scholars|fellows) will (?:conduct|undertake|complete) "
    r"(?:an? )?(?:faculty[- ]mentored|supervised) research project)\b", re.I,
)
_PERIOD_LABEL = re.compile(
    r"\b(?:program(?:me)? (?:dates|period)|summer research|summer\+ research and culture program(?:me)?|"
    r"internship dates|research period|(?:program(?:me)?|internship|it) (?:runs|will run)(?: from)?)"
    r"\s*[:(]?\s*$", re.I,
)
_DAY = _NAMED_DATE.replace(",?", r"\s*,?")
_TIME = r"(?:\d{1,2}(?::\d\d)?\s*[ap]\.?m\.? on )?"
_CALL = re.compile(
    rf"\b(?P<label>application (?:deadline|closes)|applications are due|deadline to submit your application|"
    rf"submit your application by|apply by|application (?:period|window))\s*:?\s*"
    rf"(?:(?:is|has been extended to) )?{_TIME}(?:{_WEEKDAY},? )?"
    rf"(?:(?P<opening>{_DAY})\s*(?:[-—–]|,? to)\s*{_TIME})?(?P<cutoff>{_DAY})\b", re.I,
)
_CODES = "|".join(sorted(SUPPORTED_FEE_CURRENCIES))
_FEE = re.compile(
    rf"\b(?:tuition(?: fees?)?|(?:course|program(?:me)?|participation|registration) fees?)(?: of| is)?\s*:?\s*"
    rf"({_PRICE}|\d+(?:[.,]\d+)* (?:{_CODES}))\b", re.I,
)


def _application(text: str, start: date) -> dict:
    calls = {}
    opens = set()
    for match in _CALL.finditer(text):
        if re.search(r"\b(?:travel|housing|grant|aid|funding|waiver|scholarship|priority|early|visa|"
                     r"faculty|mentor|recommendation|reference|letter)s?\s*[:–-]?\s+$",
                     text[max(0, match.start()-40):match.start()], re.I):
            return {}
        is_window = match["label"].lower().endswith(("period", "window"))
        if is_window != bool(match["opening"]):
            return {}
        due = _safe_parse_date(match["cutoff"])
        if not due or not 0 < (start - due).days <= 365:
            return {}
        if match["opening"]:
            opening = _safe_parse_date(match["opening"])
            if not opening or opening >= due:
                return {}
            opens.add(opening)
            calls.update(application_opens=opening, opening_evidence=match[0])
        if calls.get("deadline", due) != due or len(opens) > 1:
            return {}
        calls.update(deadline=due, deadline_evidence=match[0])
    if not calls or any(d != calls["deadline"] for d, _ in _all_deadlines(text, start)):
        return {}
    return calls


def _residence(text: str, span: str, project: str) -> dict:
    """A physical task and a participant destination must agree on the same call."""
    campus = re.search(r"conduct research full[- ]time and in person on the ([\w -]{3,50} campus)\b", text, re.I)
    if campus:
        return dict(mode="in-person", location=campus[1], mode_evidence=campus[0])
    if re.search(r"\b(?:labs?|laboratory|assigned research groups)\b", project, re.I):
        destination = re.search(
            r"(?:round-trip air travel to|travel grants to and from|will be accommodated in|Arrival in) "
            r"([A-Z][a-zÀ-ÿ'-]{2,})\b(?=[,.]|\s+[A-Z][a-z]+ \d{1,2}, 20\d{2})", text,
        )
        venue = re.search(re.escape(span) + r" ([A-Z][a-z]+, [A-Z][a-z]+) Program Introduction\b", text)
        if venue and destination:
            return dict(attendance_unconfirmed=True)
        if venue or destination:
            place = venue or destination
            if re.search(r"\b(?:no|not|optional|without|previously|last year)\b[^.]{0,42}$",
                         text[max(0, place.start()-64):place.start()], re.I):
                return dict(attendance_unconfirmed=True)
            return dict(mode="in-person", location=place[1], mode_evidence=project)
    return dict(attendance_unconfirmed=True)


def _terms(text: str) -> dict | None:
    # Preserve the headline fee by itself. Dorm rent or a monthly allowance
    # in the same section must not replace it during currency conversion.
    fields = {}
    fees = {m[1]: m[0] for m in _FEE.finditer(text)}
    if len(fees) > 1:
        return None
    if fees:
        price, evidence = next(iter(fees.items()))
        fields.update(fee=price, fee_evidence=evidence)
    if benefit := re.search(r"\b\w+ Scholars[’'] benefits include a stipend, [^.]{5,148}\.", text):
        fields.update(funding_available=True, funding_type=["stipend"], funding_evidence=benefit[0])
    elif waived := re.search(r"\bWaived fees of tuition, registration and on-campus housing\b", text):
        # A short headline cannot stand for a conditional waiver. The next
        # sentence may describe a *separate* competitive travel award.
        tail = text[waived.end():].lstrip()
        if (fees or re.match(r"(?:for|if|only|when|upon|subject to|available to|limited to|provided to|"
                             r"may|might|can|are|require[sd]?)\b", tail, re.I)
                or re.search(r"\b(?:not|no|conditional|possible|partial|selected|eligible|only)\b[^.]{0,45}$",
                             text[:waived.start()], re.I)):
            return None
        fields.update(funding_available=True, funding_type=["tuition waiver", "accommodation support"],
                      funding_evidence=waived[0], funding_scope=waived[0])
    elif limited := re.search(r"\b(?:primary )?funding (?:sources )?(?:are|is) "
                              r"(?:limited|restricted|reserved|available (?:only|exclusively)) "
                              r"[^?!]{5,115}?residents\.", text, re.I):
        if not (re.search(r"\blimited\b", limited[0], re.I) or AWARD_RESTRICTION.search(limited[0])):
            return None
        fields.update(funding_scope=limited[0])
    # An FAQ declining a waiver cannot be treated as an award.
    if re.search(r"\b(?:cannot|unable to|can’t)[^.]{0,115}waive the participation fee\b", text, re.I):
        fields.update(funding_available=None, funding_evidence="", funding_type=[])
    return fields


def research_intake(page: Page) -> tuple[Page, dict] | None:
    source = page.source
    if not registered_single_page(page) or _EXCLUDED.search(page.title) or _jsonld_events(page.html):
        return None

    soup = visible_programme_html(page)
    if source.region == "North America" and re.search(r"\b(?:REU|undergraduate research)\b", source.name, re.I):
        from .research_dates import dated_research_call
        if fields := dated_research_call(page, soup):
            return fields
    if source.region == "North America" and re.search(r"\b(?:REE?U|Summer Program)\b", source.name, re.I):
        from .reu_intake import university_call
        if fields := university_call(page, soup):
            return fields
    if source.region == "North America" and re.search(
            r"\b(?:summer (?:research|undergraduate|scholars)|undergraduate research program(?:me)?)\b",
            source.name, re.I):
        from .campus_intake import listed_intake
        if fields := listed_intake(page, soup):
            return fields
    if not _NAME.search(source.name):
        return None
    # Degree catalogue links and a future degree benefit are not part of the
    # current student research call. Leave all other admissions terms intact.
    for node in soup.select("a, strong"):
        if re.fullmatch(r"(?:– )?(?:Non-|Double |Graduate )?Degree Programs?(?: in English \([^)]*\))?",
                        clean_space(node.get_text(" ")), re.I):
            node.decompose()
    text = clean_space(soup.get_text(" "))
    # Permit online administration and dated archive links. An unexplained
    # online option on this call prevents confirmation of a residential stay.
    delivery = re.sub(r"\b(?:applications? online|20\d\d [A-Z]{2,8} Online)\b", "", _ADMIN.sub("", text))
    if re.search(r"\bonline\b", delivery, re.I):
        return None
    text = re.sub(r"\bOutstanding international participants applying for [A-Z]{2,10} degree programs "
                  r"in the future will be prioritized for scholarships\b", "", text)
    # Instructions conditional on being selected do not announce results.
    text = re.sub(r"\bIf selected, applicants will be required to submit (?:an? )?(?:official )?"
                  r"(?:certificate|proof) of enrol[l]?ment "
                  r"after the selection results are announced\.", "", text)
    if (is_excluded_programme(text) or _EXCLUDED.search(page.text)
            or not re.search(r"\b(?:university|undergraduates?|college|faculty|institute|research center|"
                             r"research centre|scientists?|students?)\b", text, re.I)
            or not re.search(r"\b(?:scholars|summer|REU)\b", text, re.I)
            or not re.search(r"\b(?:research|laboratory)\b", text, re.I)
            or not (project := _PROJECT.search(text))
            or re.search(r"\b(?:not|never|no longer|previously|may|optional)\b[^.;]{0,24}$",
                         text[:project.start()], re.I)):
        return None
    ranges = _date_ranges(text)
    if len(ranges) != 1 or _date_ranges(page.text) != ranges:
        return None
    start, end, span = ranges[0]
    before, _, _ = text.partition(span)
    if (not _PERIOD_LABEL.search(before) or start.year != end.year or not 21 <= (end - start).days + 1 <= 112
            or not (fields := _application(text, start)) or fields != _application(page.text, start)):
        return None
    if any(quote not in page.text for quote in (span, project[0], fields["deadline_evidence"],
                                                 fields.get("opening_evidence", ""))):
        return None
    terms = _terms(text)
    if terms is None:
        return None
    fields.update(_residence(text, span, project[0]))
    fields.update(terms)
    for heading in soup.select("h1, h2"):
        name = clean_space(heading.get_text(" ")).split(" (")[0]
        # Prefer the complete institutional heading, including "of …".
        if host := re.match(r"([A-Z][\w'-]+ University) (?!of )", name):
            name = host[1]
        if "University" in name and source.name.startswith(name + " "):
            fields.update(organizer=name)
            break
    if host := re.search(r"\b(?:launched|hosted|organised) by ([A-Z]{3,12})\.", text):
        if source.name.lower().startswith("university") and host[1] in page.text:
            fields.update(organizer=host[1])
    fields.update(
        title=source.name, programme_confirmed=True, registered_cohort=True, labelled_period=True,
        supervised_project_evidence=project[0], start_date=start, end_date=end, duration_evidence=span,
    )
    return replace(page, text=text), fields


def recover_intake(page: Page, rejected: list[str], prior: Candidate | None) -> tuple[Page, dict] | None:
    """All single-page repairs must cite supervision, the main period and the student call."""
    # Without a date or duration the edition join would discard this call.
    # Only try to complete an unambiguous student deadline, never supersede
    # an existing period, attendance decision, conflicting terms or fee.
    undated = bool(prior and not prior.deadline and not prior.application_opens and not prior.deadline_evidence
                   and not prior.opening_evidence and prior.mode == "uncertain"
                   and prior.location == page.source.region and not prior.funding_scope
                   and prior.deadline_status in ("not_open", "closed"))
    if prior and (prior.type != "summer_research_programme" or prior.start_date or prior.end_date
                  or prior.duration_days or prior.flexible_research_dates or prior.sessions
                  or prior.duration_evidence or prior.source_conflicts
                  or (not undated and (not prior.deadline or prior.deadline_status != "open"))
                  or prior.funding_available is False
                  or prior.fee or prior.fee_eur is not None):
        return None

    if not prior and (len(rejected) != 1 or rejected[0] not in {
        "programme_type_unconfirmed", "academic_placement_unconfirmed", "research_cohort_unconfirmed",
        "missing_schedule_and_deadline", "excluded_programme_or_mode", "multiple_periods",
    }):
        return None
    intake = None
    if not prior and rejected == ["missing_schedule_and_deadline"] and "-week program:" in page.text:
        from .session_options import fellowship_sessions
        intake = fellowship_sessions(page)
    if undated or (not prior and rejected == ["programme_type_unconfirmed"]):
        from .placement_calendar import placement_calendar
        intake = placement_calendar(page, prior)
        if undated and not intake:
            return None
    if prior and prior.mode != "uncertain":
        # Only replace a regional placeholder when the dated call independently
        # confirms attendance. Do not fall back to another parser on failure.
        if (prior.mode != "in-person" or prior.location != page.source.region
                or not registered_single_page(page) or _jsonld_events(page.html)):
            return None
        from .research_dates import confirmed_research_dates
        intake = confirmed_research_dates(page, prior)
        if not intake or intake[1].get("mode") != "in-person" or not intake[1].get("mode_evidence"):
            return None
    if not prior and rejected == ["excluded_programme_or_mode"] and re.search(
            r"\bundergraduate research experiences?\b", page.source.name, re.I):
        from .residential_research import residential_research
        intake = residential_research(page)
    if not intake and not prior and re.search(r"\bscholars program(?:me)?\b", page.source.name, re.I):
        from .disclosed_intake import disclosed_intake
        from .scholar_schedule import scholar_schedule
        intake = disclosed_intake(page) or scholar_schedule(page)
    # Only the explicitly reconciled scholar calendar can disambiguate
    # several periods. Other intakes still require one unique period.
    if not intake and rejected != ["multiple_periods"]:
        intake = research_intake(page)
    if not intake:
        return None
    scoped, fields = intake
    if (not fields.get("registered_cohort") or not fields.get("programme_confirmed")
            or scoped.url != page.url or scoped.source != page.source
            or not all(fields.get(k) for k in ("start_date", "end_date", "deadline",
                                               "supervised_project_evidence", "duration_evidence", "deadline_evidence"))
            or any(v not in page.text or v not in scoped.text for k, v in fields.items()
                   if k.endswith("_evidence") and v)
            or not fields["deadline"] < fields["start_date"] <= fields["end_date"]):
        return None
    if prior and not undated:
        if (prior.deadline != fields["deadline"] or (prior.application_opens
                and prior.application_opens != fields.get("application_opens"))
                or prior.application_link not in (page.url, fields.get("application_link"))):
            return None
        # A more detailed benefits section can extend the quoted offer,
        # but must not erase an existing restriction or contradict the old offer.
        if prior.funding_available:
            quote = prior.funding_evidence
            if (not fields.get("funding_available") or not quote or quote not in fields.get("funding_evidence", "")
                    or prior.funding_scope not in fields.get("funding_scope", "")):
                return None
    return intake
