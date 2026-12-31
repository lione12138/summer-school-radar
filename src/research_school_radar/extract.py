from __future__ import annotations

import re
from datetime import date, timedelta

from .run_date import current_date, evaluation_date
from .adapters import resolve_overrides
from .attendance import onsite_evidence
from .deadline_clock import timed_deadline_evidence
from .date_extraction import (
    _all_deadlines as _all_deadlines,
    _date_ranges as _date_ranges,
    _extract_deadline as _extract_deadline,
    _extract_dates as _extract_dates,
    _jsonld_events,
    _select_deadline as _select_deadline,
    application_opening,
    labelled_application_opening,
    school_application_period,
    strip_edition_dates,
)
from .fee_extraction import _extract_fee, _fee_to_eur, required_participant_fee
from .evidence import record_origin
from .financial_evidence import FEE_INCLUSION, SELF_PAID_TRAVEL, attendance_grant
from .location_extraction import HELD_IN, _extract_location, _html_label_value as _html_label_value
from .models import Candidate, Page, Source
from .eligibility import programme_audience
from .programme_scope import academic_call, cohort_period, is_summer_research, research_cohort_evidence, supervised_cohort
from .parse import (
    OPPORTUNITY_TERMS, doctoral_training_title, has_programme_signal, has_provider_course_signal,
    is_excluded_programme, is_virtual_provider_course, is_workshop_title,
)
from .session_extraction import extract_programme_sessions
from .topic_taxonomy import classify_topics, topic_match
from .utils import clean_space, evidence_window, sanitize_location


FUNDING_PATTERNS = {
    "salary": r"\b(?:students?|participants?|fellows?) (?:will )?receive (?:an? )?(?:daily |monthly )?salary\b",
    "travel grant": (
        r"travel grant[s]?|travel bursar(?:y|ies)|travel support"
        r"|travel (?:&|and) accommodation grants are available for a limited number of participants"
        r"|reimbursement of (?:their )?travel (?:costs?|expenses?)"
        r"|travel(?:\s*(?:&|and)\s*subsistence|\s+costs?)?[^.\n]{0,30}"
        r"(?:covered|reimbursed|claimed back)"
        r"|covers?[^.\n]{0,20}(?:travel costs?|airfare|flights?)"
    ),
    "scholarship": r"scholarship[s]?",
    "registration grant": r"\bregistration grants?\s+(?:is|are) available\b",
    "bursary": r"bursar(?:y|ies)",
    # "fellowship" alone is ambiguous (membership grade such as "IEEE Fellow",
    # or a separate research-fellowship job), so require a funding cue.
    "fellowship": (
        r"fellowship[s]?\s+(?:are|is)?\s*(?:available|offered|awarded|provided|on offer)"
        r"|(?:travel|attendance|mobility|registration)\s+fellowship[s]?"
        r"|(?:offers?|provides?|awards?|grant(?:s|ed)?)\s+(?:\w+\s+){0,2}fellowship[s]?"
        r"|fellowship[s]?\s+(?:to|for)\s+(?:attend|participat)"
    ),
    "tuition waiver": r"tuition waiver[s]?",
    "fee waiver": (
        r"fee waiver[s]?|registration (?:fee )?waiver|waived (?:registration|tuition) fee"
        r"|(?:register|registration)\s+free[- ]of[- ]charge|free registration"
    ),
    # Word boundaries avoid treating institution names such as the German
    # "Deutschlandstipendium" as a participant stipend on the current page.
    "stipend": r"\bstipends?\b",
    "accommodation support": (
        r"accommodation support|covered accommodation|accommodation is covered|free accommodation"
        r"|(?:accommodation|board and lodging|board|lodging|meals?)\s+"
        r"(?:is|are|will be)?\s*(?:provided\s+free[ -]of[ -](?:charge|cost)|covered)"
        r"|(?:covers?|reimburses?)\s+(?:accommodation|board|lodging|subsistence|meals)"
    ),
    "financial support": (
        r"(?:financial|funding) support\s+(?:(?:is|will be)\s+)?(?:available|offered|provided)"
        r"|funding (?:is )?available|financial assistance is available to a limited number"
        r"|fully funded|all costs?[^.\n]{0,15}covered"
    ),
}

# Words that, immediately before a funding term, signal the opposite of an
# offer, e.g. "No financial support is foreseen" or "participants are self-funded".
NEGATION_BEFORE = re.compile(
    r"\b(?:no|not|without|cannot|can't|won't)\b|self[- ]funded|own (?:expense|cost)",
    flags=re.IGNORECASE,
)

# A funding noun in navigation or footer text is not evidence that the
# opportunity funds its participants. Require a nearby concrete offer,
# participant benefit, or amount before treating the term as funding.
FUNDING_OFFER_CUE = re.compile(
    r"\b(?:available|offer(?:s|ed|ing)?|provid(?:e[sd]?|ing)|award(?:s|ed|ing)|"
    r"grant(?:ed|ing)|eligible|receive[sd]?|cover(?:s|ed|ing)?|"
    r"reimburs(?:e[sd]?|ement)|claim(?:ed)? back|waiv(?:e[sd]?|ing)|fund(?:s|ed)|supported|"
    r"included|free[- ]of[- ]charge|fully funded|"
    r"full scholarship)\b|(?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD)\s*\d|"
    r"[€$£]\s*\d",
    flags=re.IGNORECASE,
)

# An opportunity does not fund participants merely because their university or
# employer might pay.  This statement often appears far away from a vague
# boilerplate sentence such as "Financial support may be available", so the
# local negation check above cannot resolve the contradiction on its own.
PARTICIPANT_PAYMENT_RESPONSIBILITY_PATTERN = (
    rf"(?:{SELF_PAID_TRAVEL.pattern}|"
    r"\b(?:applicants?|participants?|students?)\s+"
    r"(?:(?:are|remain|will be)\s+responsible\s+for[^.\n]{0,220}"
    r"(?:fees?|costs?|expenses?|travel|accommodation)"
    r"|(?:must|should|will)\s+(?:cover|pay|fund)[^.\n]{0,100}\bown\b[^.\n]{0,80}"
    r"(?:fees?|costs?|expenses?|travel|accommodation))\b)"
)

# These are concrete participant benefits.  They may coexist with a statement
# that participants must pay whatever remains, so that statement must not erase
# them.  Only the ambiguous catch-all "financial support" is overridden.
CONCRETE_FUNDING_TYPES = frozenset(FUNDING_PATTERNS) - {"financial support"}

REGISTRATION_FEE_COVERAGE_RE = re.compile(
    r"(?:scholarships?|grants?|bursar(?:y|ies)|support)[^.\n]{0,180}"
    r"(?:cover(?:s|ed|ing)?|reimburs(?:e[sd]?|ement)|waiv(?:e[sd]?|ing))"
    r"[^.\n]{0,60}(?:the\s+)?registration fees?"
    r"|registration fees?\s+(?:(?:are|is|will be|can be|fully)\s+){0,2}"
    r"(?:covered|reimbursed|waived)\b",
    flags=re.IGNORECASE,
)
_FEE_COVERAGE_LIMIT = re.compile(
    r"\b(?:no|not|never|except|excluding|partial(?:ly)?|part of|portion of|up to|towards?|half)\b"
    r"|\d\s*%", re.I,
)

# Generic page titles that carry no opportunity identity and should be skipped
# in favour of an <h1> or og:title.
GENERIC_TITLES = {
    "home", "homepage", "welcome", "events", "event", "training", "trainings",
    "training schools", "training school", "course funding", "courses", "course",
    "search this site", "news", "calendar", "untitled", "overview", "summer schools",
    "top menu", "main menu", "menu", "navigation", "application", "applications",
    "apply", "register", "registration", "read more", "skip to main content",
    "student support", "opportunities", "vacancies", "about", "about us",
    "benefits", "quicklinks", "quick links", "page content", "for whom?", "global main menu", "search",
    "when and where?", "how to apply...", "how to apply",
    "contact", "contact us", "events archive", "upcoming events", "our events",
    "mobile menu", "our use of cookies", "cookies", "cookie settings", "newsletter", "featured", "featured posts",
}

# Substrings that mark a title as a section, archive, or navigation label
# rather than a single opportunity.
_SECTION_TITLE_WORDS = (
    "navigation",
    "archive",
    "search results",
    "important dates",
    "abstract submission",
    "governing",
    "registration & instructions",
)

ONLINE_ONLY_PATTERNS = [r"online-only", r"fully online", r"online course", r"webinar"]

# A paper title followed by journal, volume and year is not an attendance
# statement. Skip only that occurrence so a separate hybrid notice survives.
_HYBRID_SIGNAL = (
    r"(?<!delete this tab if course is not )hybrid"
    r"(?!(?-i:(?: [A-Z][\w-]*){1,6}\s*, [A-Z][\w.-]*(?: [\w.-]+){0,6}, "
    r"\d{1,4} \((?:19|20)\d{2}\)))"
)

# Phrases that say applications are over even when the page no longer shows a
# deadline date, so a past edition is never presented as still open.
# Strong signals close unconditionally; weak ones yield to an explicit
# "applications open" signal (e.g. an early-bird deadline passing while regular
# registration is still open).
_STRONG_CLOSED_PATTERNS = [
    r"no\s+longer\s+accepting\s+applications",
    # A timetable can describe future decisions while applications are open.
    # Exclude only that occurrence, retaining any separate completion notice.
    r"\bselection\s+(?:notifications?|results?)\b"
    r"(?!\s+(?:will|(?:are|is)\s+expected\s+to)\s+be\s+(?:released|sent|announced)\b)"
    r"[^.]{0,30}\b(?:released|sent|announced|out)\b",
    r"(?:^|[.!?]\s+)applications?\s+(?:are|is)\s+(?:now\s+)?closed\b",
    r"application(?:s)?\s+(?:period|window)[^.]{0,20}(?:closed|ended|over)",
    r"(?<!early\s)registration\s+is\s+closed",
]
_ONSITE_CLOSED = re.compile(
    r"\b(?:in[- ]person|on[- ]?site|physical)\s+(?:registration|applications?)\b"
    r"[^.!?]{0,90}?\b(?:is|are|have|has|now)\s+(?:now\s+)?(?:been\s+)?closed\b", re.I,
)


def onsite_registration_closed(text: str) -> bool:
    """An open remote stream cannot reopen a closed physical registration."""
    return bool(_ONSITE_CLOSED.search(text))


_WEAK_CLOSED_PATTERNS = [
    # Require an application/registration context: a bare "deadline has passed"
    # may be an early-bird or abstract deadline while the school is still open.
    r"(?:applications?|registration)[^.]{0,30}has\s+passed",
    r"applications?[^.]{0,25}(?:are|have|is|now)[^.]{0,15}closed",
    r"applications?\s+(?:are\s+|have\s+|has\s+)?closed",
    r"registration[^.]{0,25}(?:is\s+)?closed",
]
_NOT_OPEN_PATTERNS = [
    r"\bnot an application form\b[^.!?]{0,120}[.!?]\s+[^.!?]{0,65}\bonce the application portal opens\b",
    r"applications?[^.\n]{0,40}(?:not yet|not currently)\s+open",
    r"registration[^.\n]{0,40}(?:not yet|not currently)\s+open",
    r"applications?[^.\n]{0,40}(?:are|is)\s+not\s+open(?:ed)?(?:\s+yet)?",
    r"registration[^.\n]{0,40}(?:are|is)\s+not\s+open(?:ed)?(?:\s+yet)?",
    r"(?:applications?|registration)(?!\s+review\b)[^.\n]{0,40}(?:will|is expected to)\s+(?:open|start|begin)",
]
_APPLICATIONS_OPEN_PATTERNS = [
    r"applications?[^.]{0,15}(?:are|is)[^.]{0,10}open",
    r"apply\s+(?:now|here|online|today|by)",
    r"now\s+accepting\s+applications",
    r"applications?\s+(?:are\s+)?(?:invited|welcome)",
    r"call\s+for\s+applications",
    r"registration[^.]{0,15}(?:is\s+)?open",
    r"applications?\s+open",
]


def _applications_closed(text: str) -> bool:
    if onsite_registration_closed(text) or any(re.search(p, text, flags=re.IGNORECASE) for p in _STRONG_CLOSED_PATTERNS):
        return True
    if any(re.search(p, text, flags=re.IGNORECASE) for p in _WEAK_CLOSED_PATTERNS):
        return not any(re.search(p, text, flags=re.IGNORECASE) for p in _APPLICATIONS_OPEN_PATTERNS)
    return False


def _applications_not_open(text: str) -> bool:
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in _NOT_OPEN_PATTERNS)


IN_PERSON_PATTERNS = [
    r"\bin[- ]person\b",
    r"\bon[- ]?site\b",
    r"\bresidential\b",
    r"field school",
    r"\bvenue\b(?!\s+(?:financial (?:support|aid)|scholarships|registration fees?|programme? lecturers)\b)",
    r"hosted in",
    r"will be hosted at",
    rf"will {HELD_IN}",
    r"(?:takes?|will take) place at (?:the )?[^.]{1,50}\bsites? in [A-Z]",
    r"course at (?:EMBL|the European Bioinformatics Institute)",
]


def extract_candidate(page: Page, profile: dict, *, as_of: date | None = None,
                      allow_undated_discovery: bool = False,
                      skips: dict[str, list[str]] | None = None) -> Candidate | None:
    from .edition_links import registered_single_page

    single = registered_single_page(page)
    if single and "aria-controls" in page.html and "Summer Research Program [Application" in page.text:
        from .research_panels import summer_panel
        if intake := summer_panel(page):
            scoped, fields = intake
            return _extract_candidate(scoped, profile, as_of=as_of, skips=skips,
                                      verified_intake=False, research_fields=fields)
        if skips is not None:
            skips.setdefault(page.source.name, []).append("unverified_research_panel")
        return None
    reasons = {} if single else skips
    candidate = _extract_candidate(page, profile, as_of=as_of, allow_undated_discovery=allow_undated_discovery,
                                   skips=reasons, verified_intake=False)
    if not single or (candidate and candidate.start_date):
        return candidate
    from .research_intake import recover_intake
    rejected = reasons.get(page.source.name, [])
    with evaluation_date(as_of):
        intake = recover_intake(page, rejected, candidate)
    if intake:
        scoped, fields = intake
        return _extract_candidate(scoped, profile, as_of=as_of, skips=skips,
                                  verified_intake=False, research_fields=fields)
    if skips is not None and rejected:
        skips.setdefault(page.source.name, []).extend(rejected)
    return candidate


def _extract_candidate(page: Page, profile: dict, *, verified_intake: bool, as_of: date | None = None,
                       allow_undated_discovery: bool = False,
                       skips: dict[str, list[str]] | None = None,
                       research_fields: dict | None = None) -> Candidate | None:
    from .provider_content import course_body, labelled_school, multiple_training_cards
    from .programme_scope import research_visit

    def skip(reason: str) -> None:
        if skips is not None:
            skips.setdefault(page.source.name, []).append(reason)

    page = course_body(page)
    if multiple_training_cards(page):
        return skip("multiple_programmes")
    from .asia_adapters import school_body as asian_school_body
    page = asian_school_body(page)
    from .training_adapters import programme_body
    page = programme_body(page)
    from .us_school_adapters import school_body
    page = school_body(page)
    from .seasonal_adapters import seasonal_body
    page = seasonal_body(page)
    with evaluation_date(as_of):
        overrides = research_fields or {**labelled_school(page), **resolve_overrides(page)}
        if page.source.programme_key and not overrides:
            from .registered_call import labelled_call
            overrides = labelled_call(page)
    # A linked student intake has already established the programme type
    # from its registered documents. All other checks still run on the root.
    if (verified_intake and page.source.programme_key and page.source.layer == "1"
            and not page.stale_if_error and page.url == page.source.url
            and set(page.source.evidence_urls) == {"application", "programme"}):
        overrides.update(programme_confirmed=True, registered_cohort=True)
    if page.source.layer == "discovery":
        from .discovery_content import discovery_overrides
        overrides = {**discovery_overrides(page), **overrides}
    if teaching_title := doctoral_training_title(page):
        overrides.setdefault("title", teaching_title)
        overrides.setdefault("programme_confirmed", True)
    academic = academic_call(page.title, page.url)
    if academic and not supervised_cohort(page.text):
        return skip("academic_placement_unconfirmed")
    if (
        not _has_opportunity_signal(page.text)
        and not academic
        and not has_provider_course_signal(page)
        and not overrides.get("programme_confirmed")
    ):
        return skip("programme_type_unconfirmed")
    if is_virtual_provider_course(page):
        return skip("excluded_programme_or_mode")
    if is_excluded_programme(page.text):
        from .school_scope import degree_context
        scope, facts = degree_context(page)
        if scope == page.text or is_excluded_programme(scope):
            return skip("excluded_programme_or_mode")
        for key, value in facts.items():
            if key == "source_conflicts":
                overrides.setdefault(key, []).extend(value)
            else:
                overrides.setdefault(key, value)

    text = page.text
    # schema.org JSON-LD is authoritative when the page describes exactly one
    # event; several event nodes mean a calendar/listing page. A per-site adapter
    # still wins over JSON-LD where one exists.
    jsonld = _jsonld_events(page.html)
    if len(jsonld) == 1:
        event = jsonld[0]
        overrides.setdefault("start_date", event["start_date"])
        overrides.setdefault("end_date", event["end_date"])
        if event["location"]:
            overrides.setdefault("location", event["location"])
        if event["name"]:
            overrides.setdefault("jsonld_name", event["name"])
        if event.get("sessions"):
            overrides.setdefault("sessions", event["sessions"])

    ranges = _date_ranges(text)
    sessions = list(overrides.get("sessions", [])) or extract_programme_sessions(text, page.html)
    title_hint = page.title + " " + text
    cohort_signals = title_hint + (" Application" if page.source.evidence_urls.get("application") else "")
    needs_cohort = (not academic and not research_fields and is_summer_research(title_hint)
                    and not research_cohort_evidence(cohort_signals))
    if (needs_cohort and not (ranges or sessions or jsonld) and overrides.get("registered_cohort")
            and (supervision := overrides.get("supervised_project_evidence")) and supervision in text):
        # Separately stated calendar endpoints have already been checked
        # against the placement, supervision, campus and student call.
        needs_cohort = False
    if needs_cohort and len(ranges) == 1 and not (overrides or sessions or jsonld):
        # Resolve the student cutoff before the generic selector sees later
        # deadlines for accepting an offer or submitting a recommendation.
        from .cohort_recall import confirmed_cohort
        overrides.update(confirmed_cohort(page, ranges[0], as_of=as_of))
        needs_cohort = not overrides
    if (page.source.programme_key and not page.stale_if_error and not sessions and not jsonld
            and not overrides.get("start_date") and not overrides.get("source_conflicts")):
        if len(ranges) >= 3:
            from .registered_schedule import resolved_schedule
            overrides.update(resolved_schedule(page))
            sessions = list(overrides.get("sessions", []))
        if len(ranges) == 1:
            from .participant_terms import participant_terms
            terms = participant_terms(page, ranges[0])
            has_support = any(key.startswith("funding_") for key in overrides)
            has_fee = not overrides.keys().isdisjoint({"fee", "fee_eur", "fee_evidence"})
            has_mode = not overrides.keys().isdisjoint({"mode", "mode_evidence"})
            for field, value in terms.items():
                # Never attach a new quote to a different, pre-existing claim.
                if ((field.startswith("funding_") and has_support)
                        or (field.startswith("fee") and has_fee)
                        or (field.startswith("mode") and has_mode)):
                    continue
                overrides.setdefault(field, value)
    structured_dates = overrides.get("start_date") is not None or bool(sessions)
    session_start = min((session.start_date for session in sessions), default=None)
    session_end = max((session.end_date for session in sessions), default=None)
    start = overrides.get("start_date") or session_start or (ranges[0][0] if ranges else None)
    end = overrides.get("end_date") or session_end or (ranges[0][1] if ranges else None)
    if overrides.get("flexible_research_dates"):
        start = end = None
    if sessions:
        duration_evidence = str(overrides.get("duration_evidence", "")) or "; ".join(
            f"{session.name}: {session.start_date.isoformat()} to {session.end_date.isoformat()}"
            for session in sessions
        )
    elif structured_dates and overrides.get("duration_evidence") and (
        page.source.layer == "discovery" or overrides.get("labelled_period")
    ):
        # A registration window on the same page is not evidence for the event dates.
        duration_evidence = str(overrides["duration_evidence"])
    else:
        duration_evidence = ranges[0][2] if ranges else str(overrides.get("duration_evidence", ""))
    if overrides.get("flexible_research_dates"):
        duration_evidence = str(overrides.get("duration_evidence", ""))
    deadlines = _all_deadlines(text, event_start=start)
    chosen = _select_deadline(deadlines)
    override_deadline = overrides.get("deadline")
    if "deadline" in overrides:
        # An adapter/JSON-LD deadline wins; its own evidence describes it, so the
        # text-extracted evidence must not be attached to a different date.
        deadline = override_deadline
        deadline_evidence = str(overrides.get("deadline_evidence", ""))
    elif chosen:
        deadline = chosen[0]
        deadline_evidence = chosen[1]
        others = [d.isoformat() for d, _ in deadlines if d != chosen[0]]
        if others:
            deadline_evidence += f" (other dates listed: {', '.join(others[:3])})"
    else:
        deadline = None
        deadline_evidence = ""

    # Drop listing, calendar, and navigation pages. A single opportunity has one
    # clear date range or a governing deadline. Three or more event ranges is a
    # calendar even if it also quotes a deadline; and with no deadline at all only
    # an exact single range looks like one opportunity.
    event_count = 1 if structured_dates else max(len(ranges), len(jsonld))
    supplemental_application_page = _applications_not_open(text) or bool(overrides.get("fee") or _extract_fee(text))
    # An explicitly linked Dates page may complete a temporary discovery
    # record. The caller discards it unless both teaching dates and cutoff resolve.
    provisional = allow_undated_discovery and page.source.layer == "discovery" and event_count == 0
    if (not overrides.get("flexible_research_dates")
            and (event_count >= 3 or (deadline is None and event_count != 1
                                     and not supplemental_application_page and not provisional))):
        return skip("multiple_periods" if event_count > 1 else "missing_schedule_and_deadline")

    preferred_topics = profile.get("preferred_topics", [])
    topic_text = overrides.get("topic_text") or _topic_source_text(page, title_hint=str(overrides.get("jsonld_name", "")))
    topics = [topic for topic in preferred_topics if _topic_in_text(topic, topic_text)]
    if needs_cohort:
        return skip("research_cohort_unconfirmed")
    cohort = academic or is_summer_research(title_hint) or overrides.get("registered_cohort")
    programme_type = "summer_research_programme" if cohort else _programme_type(text)
    if "funding_type" in overrides:
        funding_types = overrides["funding_type"]
    else:
        funding_types = [
            label for label, pattern in FUNDING_PATTERNS.items() if _funding_is_offered(text, pattern)
        ]
    payment_responsibility_evidence = evidence_window(
        text,
        PARTICIPANT_PAYMENT_RESPONSIBILITY_PATTERN,
    )
    if payment_responsibility_evidence and page.source.layer == "discovery":
        # A fixed window can cut an adjacent sentence about included costs
        # mid-word. Keep the two sentences together when the boundary is clear.
        costs = re.search(
            PARTICIPANT_PAYMENT_RESPONSIBILITY_PATTERN
            + r"[^.]{0,160}\.\s+(?:Lunch(?:es)?|Meals|Excursions|Accommodation)\b[^.]{1,120}\.",
            text, re.I,
        )
        if costs and costs.start() == text.find(payment_responsibility_evidence):
            payment_responsibility_evidence = costs.group()
        elif SELF_PAID_TRAVEL.match(payment_responsibility_evidence) and ". " in payment_responsibility_evidence:
            payment_responsibility_evidence = payment_responsibility_evidence.partition(". ")[0] + "."
    if (
        "funding_available" not in overrides
        and payment_responsibility_evidence
        and not CONCRETE_FUNDING_TYPES.intersection(funding_types)
    ):
        funding_types = []
        funding_available = False
        funding_evidence = payment_responsibility_evidence
    else:
        funding_available = overrides.get("funding_available", True if funding_types else None)
        funding_evidence = str(
            overrides.get("funding_evidence", _funding_offer_evidence(text))
        )
    funding_scope = str(overrides.get("funding_scope", _funding_scope(text)))
    if (funding_available is True and not funding_scope and not sessions and not jsonld
            and len(ranges) == len(deadlines) == 1 and (start, end) == ranges[0][:2]
            and deadline == deadlines[0][0] and not overrides.get("source_conflicts")
            and not any(key.startswith("funding_") for key in overrides)):
        from .funding_edition import current_award
        stipend_only = (programme_type == "summer_research_programme" and funding_types == ["stipend"]
                        and not supplemental_application_page and overrides.get("fee_eur") is None)
        if offer := current_award(page, ranges[0], deadlines[0], funding_evidence, stipend_only=stipend_only):
            funding_evidence, funding_types = offer
            funding_scope = funding_evidence
    mode = overrides.get("mode") or _extract_mode(text)
    # Fall back to the JSON-LD event name when the page's HTML titles are all
    # generic ("Home", "Events", ...).
    title = str(overrides.get("title") or "") or _extract_title(page) or _clean_title(str(overrides.get("jsonld_name", "")))
    if not title or is_workshop_title(title):
        return skip("missing_title" if not title else "workshop_title")
    classification = classify_topics(title, topic_text, preferred_topics)
    # A focused teaching paragraph can describe activities without repeating
    # the subject in the heading. Keep the heading as its own verbatim quote.
    if (page.source.layer == "discovery" and not classification.evidence and topic_text != text
            and title in page.title and page.title in text):
        classification = classify_topics(title, title, preferred_topics)
    topics = classification.primary + classification.secondary
    with evaluation_date(as_of):
        eligibility = str(overrides.get("eligibility") or programme_audience(text))
    if "fee" not in overrides and (charge := required_participant_fee(text, start=start)):
        if "source_conflicts" in charge:
            charge["source_conflicts"] = [*overrides.get("source_conflicts", []), *charge["source_conflicts"]]
        overrides.update(charge)
    if "fee" in overrides:
        fee = str(overrides.get("fee", ""))
        fee_eur = overrides.get("fee_eur", _fee_to_eur(fee, profile))
    else:
        fee = _extract_fee(text)
        fee_eur = _fee_to_eur(fee, profile)
    onsite_closed = _ONSITE_CLOSED.search(text)
    if onsite_closed:
        # Continued registration and ticket prices on an online-only update
        # belong to a different participation channel. Keep the closure proof.
        deadline, deadline_evidence = None, onsite_closed[0]
        if re.search(r"\b(?:online|virtual)\b", text[onsite_closed.end():onsite_closed.end() + 220], re.I):
            mode, fee, fee_eur = "online", "", None
    # _extract_location already sanitizes, but an override (e.g. a JSON-LD
    # location) bypasses it. Never use the raw override as its own fallback:
    # doing so resurrects placeholders such as "No location set".
    override_location = str(overrides.get("location") or "")
    location = sanitize_location(override_location) if override_location else ""
    if not location:
        location = _extract_location(page.html, text, page.source.region)
    if mode == "uncertain" and _is_specific_physical_location(location, page.source.region):
        mode = "in-person"
    if (mode == "uncertain" and start and end and deadline and deadline <= start <= end
            and not (sessions or onsite_closed or page.stale_if_error or overrides.get("source_conflicts"))
            and {(s, e) for s, e, _ in ranges if e >= start} == {(start, end)}):
        period = next(quote for s, e, quote in ranges if (s, e) == (start, end))
        attendance = onsite_evidence(page, start, end, period, cohort=programme_type == "summer_research_programme")
        if attendance:
            place, overrides["mode_evidence"] = attendance
            location, mode = place or location, "in-person"
    if overrides.get("attendance_unconfirmed"):
        # A research topic or a host address alone does not establish attendance.
        mode, location = "uncertain", ""
    duration_days = (
        max((session.duration_days for session in sessions), default=None)
        if sessions
        else _duration_days(start, end)
    )

    duration_days = overrides.get("duration_days", duration_days)
    if (programme_type == "summer_research_programme" and deadline and len(deadlines) == 1
            and not (duration_days or start or end or duration_evidence or overrides.get("flexible_research_dates"))
            and mode in {"uncertain", "in-person"} and (visit := research_visit(text, page.url))):
        place, days, quote = visit
        if location == place or not _is_specific_physical_location(location, page.source.region):
            location, mode = place, "in-person"
            duration_days, duration_evidence = days, quote
            overrides.setdefault("mode_evidence", quote)
    if academic and not (duration_days or sessions or start or end or duration_evidence or overrides.get("flexible_research_dates")):
        if period := cohort_period(text):
            duration_days, duration_evidence = period

    opening = overrides.get("application_opens")
    opening_evidence = str(overrides.get("opening_evidence", ""))
    status = overrides.get("deadline_status") or _deadline_status_from_text(text, deadline, as_of=as_of)
    has_application_dates = labelled_application_opening(text) or school_application_period(text, start) is not None
    dated_call = status == "open" and (page.source.layer == "discovery" or has_application_dates)
    if not opening and (status == "not_open" or dated_call) and "deadline_status" not in overrides:
        notice = application_opening(text, deadline)
        if notice and not _applications_not_open(text.replace(notice[1], "")):
            opening, opening_evidence = notice
            status = _deadline_status(deadline, as_of=as_of)
        elif not notice and has_application_dates:
            # Explicitly conflicting opening notices cannot establish an open call.
            status = "uncertain"
    if onsite_closed:
        status = "closed"
    elif opening and opening > (as_of or current_date(date.today)) and status != "closed":
        status = "not_open"
    if (status == "open" and deadline and len(deadlines) == 1 and deadlines[0][0] == deadline
            and not (sessions or overrides.get("source_conflicts"))):
        deadline_evidence = timed_deadline_evidence(page, deadline, deadline_evidence, opening)
    if (funding_available is None and not (funding_types or funding_evidence or funding_scope)
            and "funding_available" not in overrides and status == "open"
            and not (sessions or page.stale_if_error or overrides.get("source_conflicts"))
            and start and end and deadline and deadline <= start <= end
            and len(deadlines) == 1 and deadlines[0][0] == deadline
            and len(ranges) == 1 and ranges[0][:2] == (start, end)
            and (offer := attendance_grant(text, start.year))):
        funding_available = True
        funding_types = ["competitive grant"]
        funding_scope = funding_evidence = offer

    # Transparent confidence: the fraction of the four high-risk fields that were
    # resolved. This is field completeness, not a calibrated probability that
    # the values are correct or a measure of opportunity quality.
    resolved = sum(
        [
            deadline is not None,
            duration_days is not None,
            funding_available is True or fee_eur is not None,
            mode in {"in-person", "hybrid", "online"},
        ]
    )
    candidate = Candidate(
        title=str(overrides.get("title") or title),
        application_opens=opening,
        opening_evidence=opening_evidence,
        flexible_research_dates=bool(overrides.get("flexible_research_dates")),
        type=programme_type,
        organizer=str(overrides["organizer"] if "organizer" in overrides else _extract_organizer(page)),
        source_layer=str(page.source.layer),
        registry_id=page.source.source_id if page.source.layer != "discovery" else "",
        region_priority=_region_priority(page.source.region, profile),
        location=location,
        mode=mode,
        start_date=start,
        end_date=end,
        duration_days=duration_days,
        deadline=deadline,
        deadline_status=status,
        funding_available=funding_available,
        funding_type=funding_types,
        funding_evidence=funding_evidence,
        topic_keywords=topics,
        primary_topics=classification.primary,
        secondary_topics=classification.secondary,
        topic_evidence=classification.evidence,
        eligibility=eligibility,
        target_level=overrides.get("target_level") or _target_level(eligibility),
        fee=fee,
        fee_eur=fee_eur,
        application_link=str(overrides.get("application_link") or page.url),
        source_url=page.url,
        summary=str(overrides.get("summary") or _summary(text, page.html)),
        recommendation_reason="",
        risk_points="",
        source_conflicts=list(overrides.get("source_conflicts", [])),
        funding_scope=funding_scope,
        sessions=sessions,
        deadline_evidence=deadline_evidence,
        duration_evidence=duration_evidence,
        mode_evidence="" if overrides.get("attendance_unconfirmed") else overrides.get("mode_evidence") or _mode_evidence(text),
        extraction_confidence=round(resolved / 4, 2),
        fee_evidence=str(overrides.get("fee_evidence") or fee),
    )
    if (page.source.layer == "1" and (quote := overrides.get("attendance_quote"))
            and quote == candidate.mode_evidence and quote in page.text and page.url == page.source.url):
        candidate.evidence_excerpts["mode"] = quote
        record_origin(candidate, "mode", page.url)
        if (selection := overrides.get("selection_quote")) and selection in page.text:
            candidate.evidence_excerpts["eligibility"] = selection
            record_origin(candidate, "eligibility", page.url)
        if (route := overrides.get("application_quote")) and route in page.text and candidate.application_link == page.url:
            candidate.evidence_excerpts["application_link"] = route
            record_origin(candidate, "application_link", page.url)
    if (research_fields and funding_scope and funding_scope not in funding_evidence
            and funding_scope == research_fields.get("funding_scope") and funding_scope in page.text):
        candidate.evidence_excerpts["funding_scope"] = funding_scope
    if (page.source.layer == "discovery" and (credit := overrides.get("organizer_evidence"))
            and credit == candidate.organizer and credit in page.text):
        candidate.evidence_excerpts["organizer"] = credit
        record_origin(candidate, "organizer", page.url)
    from .application_materials import application_materials
    if materials := application_materials(page, candidate, ranges, deadlines, jsonld):
        candidate.evidence_excerpts["application_materials"] = materials
        record_origin(candidate, "application_materials", page.url)
    return candidate


def sample_candidate(profile: dict) -> Candidate:
    today = current_date(date.today)
    deadline = today + timedelta(days=60)
    start = today + timedelta(days=120)
    end = start + timedelta(days=10)
    page = Page(
        url="https://example.org/hydrology-winter-school",
        title="Example Hydrology Winter School",
        text=(
            "Example Hydrology Winter School is an in-person residential training school hosted in Germany. "
            f"Dates: {start:%d %B %Y} to {end:%d %B %Y}. "
            f"Application deadline: {deadline:%d %B %Y}. "
            "Travel grants and tuition waivers are available for selected PhD, MSc and early-career researchers. "
            "Topics include hydrology, climate extremes, water resources, environmental modelling and remote sensing. "
            "Fee: 300 EUR."
        ),
        html="",
        source=Source(
            name="Sample Institute",
            url="https://example.org/hydrology-winter-school",
            layer="sample",
            region="continental Europe",
            source_type="sample",
        ),
        fetched_at=current_date(date.today),
    )
    candidate = extract_candidate(page, profile)
    if candidate is None:
        raise RuntimeError("sample candidate failed extraction")
    return candidate


def _funding_is_offered(text: str, pattern: str) -> bool:
    """True only when a funding term has nearby evidence of a real offer."""
    return _funding_offer_match(text, pattern) is not None


_DECLINED_AWARD = re.compile(
    r"\b(?:can['’]t|cannot|can not|do not|don['’]t|unable to|will not|won['’]t) "
    r"(?:offer|provide|award) (?:any |a |the )?(?:scholarships?|bursaries|grants?|financial support)\b", re.I,
)


def _funding_offer_match(text: str, pattern: str) -> re.Match | None:
    for match in re.finditer(pattern, text, flags=re.IGNORECASE):
        if match[0].lower() == "scholarship" and re.match(r"\s+organi[sz]ation\b", text[match.end():], re.I):
            continue
        if match[0].casefold() == "scholarships" and text.startswith(" & Awards", match.end()):
            # Repeated department navigation can be adjacent to a genuine stipend.
            continue
        before = text[max(0, match.start() - 40):match.start()]
        if NEGATION_BEFORE.search(before):
            continue
        # "Cover travel costs" is an expense when the participant is the payer.
        # Exclude only that clause, retaining separate awards on the same page.
        start, end = max(0, match.start() - 80), match.end() + 120
        if any(p.start() <= match.start() < p.end() for p in SELF_PAID_TRAVEL.finditer(text, start, end)):
            continue
        if any(p.start() < match.end() and match.start() < p.end() for p in FEE_INCLUSION.finditer(text, start, end)):
            continue
        # A question and the negative answer may both mention the award.
        # A denied offer must supply neither the award nor its positive verb.
        denials = list(_DECLINED_AWARD.finditer(text, start, end))
        if any((m.start() < match.end() and match.start() < m.end()) or (
            m.start() >= match.end() and re.fullmatch(
                r"[^.!?]{0,48}\?\s*(?:A:\s*)?(?:Sadly,\s*)?(?:we\s+)?",
                text[match.end():m.start()], re.I,
            )
        ) for m in denials):
            continue
        context = _DECLINED_AWARD.sub("", text[start:end]) if denials else text[start:end]
        if FUNDING_OFFER_CUE.search(SELF_PAID_TRAVEL.sub("", context)):
            return match
    return None


def _funding_scope(text: str) -> str:
    if re.search(r'For the accepted applicants, the total cost of accommodation and meals will be covered', text, re.I):
        scope = 'Accommodation and meals covered'
        if re.search(r'possible to ask for financial support to cover travel', text, re.I):
            return scope + '; travel support may be requested; amount specified in acceptance letter.'
        return scope + '; travel support is not stated.'
    coverage = REGISTRATION_FEE_COVERAGE_RE.search(text)
    if coverage and not _FEE_COVERAGE_LIMIT.search(_sentence_window(text, coverage.start(), coverage.end())):
        return "registration fee covered"
    return ""


def _funding_offer_evidence(text: str) -> str:
    """Return a concrete participant-benefit sentence, not a menu label.

    Funding nouns frequently occur in global navigation and recent-post lists.
    Reuse the same nearby-offer requirement used for classification, preferring
    an explicit coverage statement when one is available.
    """
    board = re.search(r'For the accepted applicants, the total cost of accommodation and meals will be covered\.', text, re.I)
    if board:
        travel = re.search(r'It is possible to ask for financial support to cover travel[^.]*\.', text, re.I)
        return ' '.join(part for part in (board[0], travel[0] if travel else '') if part)
    # A grant limit often sits one sentence before a list of benefits or an
    # award ceiling. Keep both together instead of presenting a universal offer.
    limited = re.search(
        r"\b(?:Financial assistance is available to a limited number of participants|"
        r"Travel (?:&|and) accommodation grants are available for a limited number of participants|"
        r"Limited financial assistance is provided by [^.\n]{1,120} in the form of travel grants?|"
        r"A limited number of [^.\n]{0,65}(?:registration grants?|travel grants?|scholarships?|bursaries)"
        r" (?:is|are) available)"
        r"[^.\n]{0,170}\.?(?:\s+(?:For full details|These funds|Your place in the meeting is only confirmed)"
        r"[^.\n]{0,220}\.?)?", text, re.I,
    )
    if limited:
        return clean_space(limited[0])
    # A section heading such as "Duration and Scholarship" may precede
    # the actual amount and its conditions by a full sentence.
    award = re.search(
        r"\b(?:(?:all|selected|admitted|accepted) )?(?:students|participants|interns|fellows) "
        r"(?:will )?receive (?:an? )?(?:\w+ ){0,3}(?:scholarship|stipend|grant|allowance) "
        r"(?:of |worth )?(?:[€$£₹¥]|[A-Z]{3} )\d", text, re.I,
    )
    if award:
        return _sentence_window(text, award.start(), award.end())
    salary = re.search(FUNDING_PATTERNS["salary"], text, re.I)
    if salary and not NEGATION_BEFORE.search(text[max(0, salary.start() - 40):salary.start()]):
        preceding = text[max(0, salary.start() - 160):salary.start()]
        lodging = re.search(r"[^.]{0,90}accommodation provided free[ -]of[ -](?:charge|cost)[^.]*\.", preceding, re.I)
        statement = _sentence_window(text, salary.start(), salary.end())
        return clean_space(f"{lodging[0]} {statement}") if lodging else statement
    scope_match = REGISTRATION_FEE_COVERAGE_RE.search(text)
    if scope_match:
        return _sentence_window(text, scope_match.start(), scope_match.end())
    for pattern in FUNDING_PATTERNS.values():
        if match := _funding_offer_match(text, pattern):
            return _sentence_window(text, match.start(), match.end())
    return ""


def _sentence_window(text: str, start: int, end: int) -> str:
    sentence_start = max(text.rfind(".", 0, start), text.rfind("\n", 0, start)) + 1
    # Decimal fractions in salary and scholarship amounts are not sentence ends.
    sentence_break = re.search(r"\.(?!\d)", text[end:])
    period = end + sentence_break.start() if sentence_break else -1
    newline = text.find("\n", end)
    candidates = [value for value in (period, newline) if value >= 0]
    sentence_end = min(candidates) + 1 if candidates else min(len(text), end + 180)
    return clean_space(text[sentence_start:sentence_end])


def _has_opportunity_signal(text: str) -> bool:
    return has_programme_signal(text)


def _is_specific_physical_location(location: str, fallback_region: str) -> bool:
    value = clean_space(location).casefold()
    fallback = clean_space(fallback_region).casefold()
    return bool(value and value not in {fallback, "global", "europe", "continental europe", "uk and nearby"})


def _programme_type(text: str) -> str:
    lowered = text.lower()
    for term in OPPORTUNITY_TERMS:
        if term in lowered:
            return term
    return "research training"


def _registered_reu_heading(page: Page, soup) -> str:
    """A department can pair its summer call with an academic-year placement."""
    if (not page.source.programme_key or page.stale_if_error or not page.html
            or not re.match(r"^undergraduate opportunities\b", page.title, re.I)):
        return ""
    main = soup.select("main")
    if len(main) != 1:
        return ""
    headers = main[0].find_all("h3", recursive=False)
    named = [h for h in headers if is_summer_research(_heading_title(h))]
    if (len(named) != 1 or named[0].find("a") or named[0].find_parent(["a", "aside", "nav"])
            or named[0].has_attr("hidden") or named[0].get("aria-hidden") == "true"):
        return ""
    title = _heading_title(named[0])
    if not re.fullmatch(r"Summer Research Experiences? for Undergraduates? \(REU\)", title, re.I):
        return ""
    paragraph = named[0].find_next_sibling()
    if not paragraph or paragraph.name != "p":
        return ""
    schedule = clean_space(paragraph.get_text(" "))
    periods = _date_ranges(schedule)
    deadlines = _all_deadlines(schedule)
    if (len(periods) != 1 or len(deadlines) != 1 or deadlines[0][0] > periods[0][0]
            or f"{title} {schedule}" not in page.text or periods != _date_ranges(page.text)
            or _select_deadline(_all_deadlines(page.text)) != deadlines[0]):
        return ""
    return title


def _title_candidates(page: Page):
    raw_candidates: list[str] = []
    # Discovery titles come from the fetched main content. Global navigation
    # and cookie dialogs may otherwise precede the actual programme heading.
    if page.source.layer == "discovery" and (has_programme_signal(page.title) or academic_call(page.title, page.url)):
        raw_candidates.append(page.title)
    if page.html:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(page.html, "html.parser")
        if reu := _registered_reu_heading(page, soup):
            raw_candidates.append(reu)
        if page.source.programme_key:
            # A menu, search dialog or alumni sidebar can have its own H1.
            # Use only a unique programme heading in the article's main region.
            main = soup.select("main h1")
            if len(main) == 1:
                heading = _heading_title(main[0])
                if has_programme_signal(heading):
                    raw_candidates.append(re.sub(r"^Home (?=.+\bREU Site\b)", "", heading))
        headings = [_heading_title(item) for item in soup.find_all(["h1", "h2"], limit=8)]
        if (page.source.programme_key and (has_programme_signal(_clean_title(page.title))
                or re.fullmatch(r"[\w -]+ REU(?: Summer 20\d{2})?", _clean_title(page.title)))
                and not any(has_programme_signal(h) for h in headings)):
            raw_candidates.append(page.title)
        raw_candidates.extend(
            sorted(
                headings,
                key=lambda value: not (any(term in value.casefold() for term in OPPORTUNITY_TERMS)
                                       or is_summer_research(value)),
            )
        )
        meta = soup.find("meta", property="og:title")
        if meta and meta.get("content"):
            raw_candidates.append(clean_space(str(meta["content"])))
    yield from raw_candidates
    yield page.title or ""

    # Some dedicated school pages put the call under a generic "Overview".
    # Only consider this after every ordinary title has failed validation.
    if (not page.html or page.source.layer != "1" or page.source.source_type != "summer_school"
            or not page.source.programme_key or page.stale_if_error):
        return
    from .discovery_filter import _named_title
    from .programme_scope import PROGRAMME_RE

    ranges = _date_ranges(page.text)
    deadlines = _all_deadlines(page.text)
    if len(ranges) != 1 or len(deadlines) != 1:
        return
    start, end, dates = ranges[0]
    cutoff, evidence = deadlines[0]
    if cutoff > start or start.year != end.year:
        return
    for node in soup.select(
        'header, footer, nav, aside, template, noscript, script, style, del, s, [hidden], [aria-hidden="true"], '
        '.related-events, .related-posts, .sidebar, [role="navigation"], [role="complementary"]'
    ):
        node.decompose()
    for node in soup.find_all(style=re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)):
        node.decompose()
    headings = [h for h in soup.select("h3") if PROGRAMME_RE.search(_heading_title(h))]
    if len(headings) != 1 or headings[0].find("a") or headings[0].find_parent("a"):
        return
    heading = headings[0]
    article = heading.find_parent(["article", "main"])
    title = _heading_title(heading)
    if (article is None or not _named_title(title) or _clean_title(title) != title
            or re.findall(r"\b20\d{2}\b", title) != [str(start.year)]
            or evidence not in clean_space(soup.get_text(" "))):
        return
    visible = clean_space(article.get_text(" "))
    if (f"{title} {dates}" in visible and f"{title} {dates}" in page.text
            and re.search(rf"{re.escape(title)}(?: \([^)]{{1,24}}\))? (?:invites|welcomes) applications\b", visible, re.I)):
        yield title


def _extract_title(page: Page) -> str:
    """Best opportunity title, or "" if the page only offers generic labels."""
    for raw in _title_candidates(page):
        title = _clean_title(raw)
        lowered = title.lower()
        is_section = any(word in lowered for word in _SECTION_TITLE_WORDS)
        if re.match(r"^(?:co[ -]?)?directors? of\b", lowered):
            continue
        # A "label: org" title (e.g. "Events: GFZ") is a page heading, not an
        # opportunity name.
        is_label_prefix = lowered.split(":", 1)[0].strip() in {"events", "event", "news"}
        # An ALL-CAPS multi-word heading is almost always a section banner
        # ("MOTIVATION AND DESCRIPTION", "WELCOME TO CISPA", "SCHOOL DEADLINES"),
        # not the event name. Require two real words so acronym titles like
        # "ICVSS 2026" are kept and the proper <title> is used for the banners.
        shout_words = [w for w in title.split() if w.isalpha() and len(w) >= 3]
        is_shout = title.isupper() and len(shout_words) >= 2
        # A homepage title ("Home CISPA Helmholtz ...") is not an opportunity.
        is_home = lowered.split(" ", 1)[0] == "home"
        if _looks_like_url(lowered):
            continue
        if (
            title
            and lowered not in GENERIC_TITLES
            and not is_section
            and not is_label_prefix
            and not is_shout
            and not is_home
            and len(title) >= 6
        ):
            return title
    return ""


def _extract_organizer(page: Page) -> str:
    """Prefer page-level publisher metadata over a broad registry label."""
    if page.html:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(page.html, "html.parser")
        for attributes in (
            {"property": "og:site_name"},
            {"name": "application-name"},
        ):
            meta = soup.find("meta", attrs=attributes)
            value = clean_space(str(meta.get("content", ""))) if meta else ""
            if value and value.casefold() not in GENERIC_TITLES:
                return value
    return page.source.name


def _topic_source_text(page: Page, *, title_hint: str = "") -> str:
    """Use article content for topic matching, excluding menus and footers."""
    if not page.html:
        return clean_space(f"{title_hint} {page.title} {page.text}")
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(page.html, "html.parser")
    root = soup.find("main") or soup.find("article") or soup.body or soup
    for element in root.find_all(["nav", "header", "footer", "aside", "script", "style", "noscript"]):
        element.decompose()
    for element in root.select('.related-events, .related-posts, .sidebar, [role="navigation"], [role="complementary"]'):
        element.decompose()
    if page.source.programme_key:
        for element in root.select(
            '.cookie-banner, .cookie-consent, #cookie-banner, #cookie-consent, '
            '[id*="cookiebanner" i], [role="dialog"][aria-label*="cookie" i]'
        ):
            element.decompose()
        # Only a confirmed archive may suppress a History heading. Stop at
        # the next peer heading even when a page builder wraps each block.
        for heading in root.select("h2, h3"):
            if not heading.parent or clean_space(heading.get_text(" ")).casefold() != "history":
                continue
            boundary = heading.find_next(["h1", "h2", "h3"] if heading.name == "h3" else ["h1", "h2"])
            nodes = []
            for node in heading.next_elements:
                if node is boundary or not any(parent is root for parent in node.parents):
                    break
                if node.name is None:
                    nodes.append(node)
            prefix = clean_space(" ".join(nodes))[:300]
            if re.search(r"\b(?:lecturers|speakers|programmes?|participants) of previous "
                         r"[^.?!]{0,70}\beditions\b", prefix, re.I):
                for node in nodes:
                    node.extract()
    content = clean_space(root.get_text(" "))
    return clean_space(f"{title_hint} {page.title} {content}")


def _heading_title(element) -> str:
    """Keep a heading's title while dropping date/location lines below ``br``.

    Event sites often place all three inside one H2. The first line can itself
    be split by markup such as ``48<sup>th</sup>``, so join lines until the first
    one containing a full date.
    """
    parts = [clean_space(part) for part in element.get_text("\n").splitlines()]
    title_parts: list[str] = []
    for part in parts:
        if not part:
            continue
        if re.search(r"\b20\d{2}\b", part) and re.search(r"\b\d{1,2}\b", part):
            break
        title_parts.append(part)
    title = clean_space(" ".join(title_parts)) or clean_space(element.get_text(" "))
    return re.sub(r"\b(\d+)\s+(st|nd|rd|th)\b", r"\1\2", title, flags=re.IGNORECASE)


def _looks_like_url(title: str) -> str | None:
    """A title that is just a bare URL or domain (e.g. "www.clivar.org") is a
    stray link, not an opportunity name."""
    lowered = title.strip().lower()
    if lowered.startswith(("http://", "https://", "www.")):
        return True
    return " " not in lowered and re.search(r"\.[a-z]{2,}$", lowered) is not None


def _clean_title(value: str) -> str:
    value = strip_edition_dates(clean_space(value))
    # Drop a trailing " | Site Name" / " - Site Name" / " • Site Name" boilerplate
    # segment. The spaced en dash ("–") is left intact because it often joins a
    # real title.
    for separator in (" | ", " - ", " • ", " :: "):
        if separator in value:
            value = value.split(separator, 1)[0].strip()
    if len(value) > 140:
        value = value[:137].rstrip() + "..."
    return value


def _mode_evidence(text: str) -> str:
    places = re.findall(
        r"\bLocation: [^:.;]{2,70} Venue: [^:.;]{2,90}(?= Deadline(?:\(s\)|s)?:)", text, re.I,
    )
    if len(places) == 1 and _extract_mode(text) == "in-person" and not re.search(
            r"\b(?:virtual|online|remote)\b", places[0], re.I):
        return places[0]
    # Prefer a labelled venue and address over an incidental "venue" in a
    # meal or transport clause. Do not change the attendance classification.
    venue = re.search(
        r"\b(?:event )?venue:? the (?:summer |winter |training )?(?:school|course) will be held at "
        r"[^.;]{3,90}, \d{1,6} [\w. ’'-]{2,65}, [\w .'-]{2,45}, [A-Z]{2} \d{5}, (?:USA|United States)\b",
        text, re.I,
    )
    if venue and not re.search(rf"\b(?:online|virtual|remote|{_HYBRID_SIGNAL})\b", text, re.I):
        return venue[0]
    for pattern in IN_PERSON_PATTERNS + ONLINE_ONLY_PATTERNS + [_HYBRID_SIGNAL]:
        window = evidence_window(text, pattern, radius=50)
        if window:
            return window
    return ""


def _deadline_status(deadline: date | None, *, as_of: date | None = None) -> str:
    if deadline is None:
        return "uncertain"
    return "open" if deadline >= (as_of or current_date(date.today)) else "closed"


def _deadline_status_from_text(
    text: str,
    deadline: date | None,
    *,
    as_of: date | None = None,
) -> str:
    # A dated call may retain its original "applications will open" notice
    # long after closing. The notice cannot move a past cutoff back to upcoming.
    status = _deadline_status(deadline, as_of=as_of)
    if status == "closed" or _applications_closed(text):
        return "closed"
    if _applications_not_open(text):
        return "not_open"
    return status


def _duration_days(start: date | None, end: date | None) -> int | None:
    if not start or not end:
        return None
    return (end - start).days + 1


def _extract_mode(text: str) -> str:
    hybrid = re.search(_HYBRID_SIGNAL, text, re.I)
    if any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in IN_PERSON_PATTERNS):
        return "hybrid" if hybrid else "in-person"
    if any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in ONLINE_ONLY_PATTERNS):
        return "online"
    return "hybrid" if hybrid else "uncertain"


def _topic_in_text(topic: str, text: str) -> bool:
    return topic_match(topic, text) is not None


def _target_level(text: str) -> str:
    levels = []
    for label, pattern in [
        ("MSc", r"\bM\.?\s?Sc\b|\bmaster\b|\bmasters\b"),
        ("PhD", r"\bPh\.?D\b|\bdoctoral\b"),
        ("postdoc", r"postdoc"),
        ("early-career researcher", r"early[- ]career"),
    ]:
        if re.search(pattern, text, flags=re.IGNORECASE):
            levels.append(label)
    return ", ".join(levels) if levels else "uncertain"


def _region_priority(region: str, profile: dict) -> str:
    if region in profile.get("priority_regions", []):
        return "priority"
    if region in profile.get("supplementary_regions", []):
        return "supplementary"
    if region == "global":
        return "global"
    return "unclassified"


def _summary(text: str, html: str = "") -> str:
    from .detail_content import has_navigation
    if html:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        main = soup.select_one("main, article, [role=main]") or soup
        body = clean_space(text)
        paragraphs = []
        for node in main.select("p"):
            if node.find_parent(["nav", "footer", "header", "aside", "form"]):
                continue
            paragraph = clean_space(node.get_text(" ", strip=True))
            if len(paragraph) < 70 or has_navigation(paragraph):
                continue
            if paragraph not in body or paragraph in paragraphs:
                continue
            paragraphs.append(paragraph)
            if sum(map(len, paragraphs)) >= 320:
                break
        if paragraphs:
            summary = " ".join(paragraphs)
            return summary[:650].rsplit(" ", 1)[0] + "…" if len(summary) > 650 else summary
        # Some course pages separate prose by line breaks, with no <p>.
        # Require one labelled block and retain only complete source sentences.
        headings = [node for node in main.select("h2, h3")
                    if clean_space(node.get_text(" ")).casefold() in {"presentation", "overview", "course overview"}]
        if len(headings) == 1 and main is not soup:
            block = headings[0].find_next_sibling()
            if (block and block.name == "div" and not block.has_attr("hidden") and block.get("aria-hidden") != "true"
                    and not block.find_parent(["nav", "aside", "footer", "form"])
                    and not block.select_one("nav, aside, form, h1, h2, h3, [hidden], [aria-hidden=true]")):
                from .evidence_snippets import sentence_ends
                prose = clean_space(block.get_text(" "))
                ends = [end for end in sentence_ends(prose + " ") if 70 <= end <= 650]
                if ends and prose in body and not has_navigation(prose):
                    return prose[:ends[-1]]
    return "" if has_navigation(text[:280]) else clean_space(text[:280])
