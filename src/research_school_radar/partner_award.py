"""Cross-check a registered tuition waiver and a separate partner-university award."""
from __future__ import annotations

from dataclasses import replace
import re

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_event_nodes, _safe_parse_date
from .edition_links import _links, _usable, _words, visible_programme_html
from .models import Candidate, Page
from .topic_taxonomy import classify_topics
from .utils import clean_space


_BY = re.compile(r"\b(?:apply(?: online)?|upload your documents) by ([a-z]+ \d{1,2}, 20\d\d)\b", re.I)
_CHARGE = re.compile(
    r"\b(?:fees?|tuition)\s*[:=]?\s*(?:(?:of|is|are) )?(?:(?:EUR|USD|GBP|CHF|€|\$|£)\s*)?\d"
    r"|(?:EUR|USD|GBP|CHF|€|\$|£)\s*\d[\d.,]*\s+(?:(?:registration|application|course|tuition) )?fees?\b"
    r"|\b(?:tuition|funding) (?:is )?(?:not|no longer) covered\b", re.I,
)
_WAIVER = re.compile(
    r"\bTuition is covered by the project for all participants, and there is no application fee\.", re.I,
)
_LIMIT = re.compile(r"\b(\d{1,3}(?:[-–]\d{1,3})?) (?:selected )?students\b", re.I)


def _section(soup, heading: str) -> str:
    labels = [h for h in soup.select("h2,h3") if _words(h.get_text(" ")) == heading]
    if len(labels) != 1:
        return ""
    sibling = labels[0].find_next_sibling()
    return clean_space(sibling.get_text(" ")) if sibling and sibling.name == "p" else ""


def _terms(soup, text: str) -> dict:
    funding = _section(soup, "funding")
    waiver = _WAIVER.match(funding)
    details = [clean_space(d.get_text(" ")) for d in soup.select("details")]
    offers = [d for d in details if re.search(r"\bOnly students from [^.]{0,90}partner universities\b", d, re.I)]
    if not waiver or funding not in text or len(offers) != 1 or offers[0] not in text:
        return {}
    # Compare the short price label, full funding paragraph and FAQ. The
    # award limit is a head count and must never be parsed as a price.
    cap = re.findall(r"\b(\d{1,3}(?:[-–]\d{1,3})?) selected students from (?:our |the )?partner universities\b",
                     text, re.I)
    if len(cap) != 1:
        return {}
    bounds = [int(n) for n in re.split("[-–]", cap[0])]
    if (not 0 < bounds[0] <= bounds[-1]
            or not re.search(r"\bonly available to students from [^.]{0,70}partner universities\b", funding, re.I)
            or "unfunded places" not in funding.lower()
            or not re.search(r"\bcovers travel\b", offers[0], re.I)):
        return {}
    for quote in (offers[0], funding):
        if (_LIMIT.findall(quote) != cap or not re.search(r"\btravel\b[^.]{0,45}\baccommodation\b", quote, re.I)
                or "meals are not covered" not in quote.lower()):
            return {}
    return dict(fee=waiver[0], fee_evidence=waiver[0], fee_eur=0.0, funding_available=True,
                funding_type=["travel grant", "accommodation support"],
                funding_evidence=offers[0], funding_scope=funding)


def _verified(row: Candidate, root: Page, application: Page, profile: dict) -> dict:
    if (root.stale_if_error or application.stale_if_error or not _usable(root.url) or not _usable(application.url)
            or not row.deadline or not row.start_date or not row.end_date or row.deadline > row.start_date
            or row.sessions or row.mode != "in-person"):
        return {}
    school, form = visible_programme_html(root), visible_programme_html(application)
    body, instructions = (clean_space(soup.get_text(" ")) for soup in (school, form))
    events = list(_jsonld_event_nodes(root.html))
    periods = _date_ranges(body)
    if (len(events) != 1 or events[0].get("url") != root.url or events[0].get("name") != row.title
            or events[0].get("eventAttendanceMode") != "https://schema.org/OfflineEventAttendanceMode"
            or events[0].get("eventStatus", "https://schema.org/EventScheduled") != "https://schema.org/EventScheduled"
            or [clean_space(h.get_text(" ")) for h in school.select("h1")] != [row.title]
            or len(periods) != 1 or periods[0][:2] != (row.start_date, row.end_date)):
        return {}
    location = events[0].get("location")
    name = location.get("name") if isinstance(location, dict) else None
    venue = f"When {periods[0][2]} Where {name}"
    if not isinstance(name, str) or len(name) < 6 or venue not in body or venue not in root.text:
        return {}
    if ({url for url, label in _links(root, soup=school) if label in {"apply now", "apply here"}} != {application.url}
            or not any(url == root.url for url, _ in _links(application, soup=form))
            or re.findall(r'\bChoose ["“]([^"”]+)["”]', instructions, re.I) != [row.title]
            or not re.search(r"\bApplications for [^.]{4,100} are open\b", instructions, re.I)
            or "no application fee" not in instructions.lower() or _CHARGE.search(body + " " + instructions)
            or re.search(r"\b(?:cancelled|postponed|closed|not yet open|fully online|online only|hybrid|"
                         r"(?:all|every) (?:accepted )?(?:students?|participants?) (?:will )?receive funding|"
                         r"meals are (?:included|covered)|no funding (?:is )?available)\b",
                         body + " " + instructions, re.I)):
        return {}
    dates = list(_BY.finditer(instructions))
    if (not dates or dates[0][0] not in application.text
            or any(_safe_parse_date(m[1]) != row.deadline for m in dates)
            or any(_safe_parse_date(m[1]) != row.deadline for m in _BY.finditer(body))
            or any((start, end) != (row.start_date, row.end_date) for start, end, _ in _date_ranges(instructions))
            or {d for d, _ in _all_deadlines(body, row.start_date)} != {row.deadline}
            or any(d != row.deadline for d, _ in _all_deadlines(instructions, row.start_date))):
        return {}
    audience = _section(school, "who should apply").partition(" Application deadline:")[0]
    terms = _terms(school, body)
    if not terms or audience not in root.text or not re.search(r"\bbachelor['’]s students\b", audience, re.I):
        return {}
    terms.update(eligibility=audience, target_level="Undergraduate", application_link=application.url,
                 deadline_evidence=dates[0][0], duration_evidence=periods[0][2], mode_evidence=venue)
    overview = _section(school, "what it is")
    if overview and overview in root.text and len(overview) <= 580:
        terms["summary"] = overview
        # Keep the venue in the location field. A site label or a funding
        # agency is not the organizer named by the teaching programme.
        operators = re.findall(
            r"\b(?:summer|spring|autumn|winter) school run jointly by "
            r"([A-Z][A-Z0-9-]{1,14} and [A-Z][A-Z0-9-]{1,14})\s*(?=[.,;])", overview,
        )
        if len(operators) == 1:
            terms["organizer"] = operators[0]
    # Applicant backgrounds in the eligibility section are not subjects taught.
    classification = classify_topics(row.title, row.title, profile.get("preferred_topics", []))
    if classification.primary:
        terms.update(primary_topics=classification.primary, secondary_topics=classification.secondary,
                     topic_keywords=classification.primary + classification.secondary,
                     topic_evidence=classification.evidence)
    return terms


def partner_award(row: Candidate, root: Page, application: Page | None, profile: dict) -> Candidate | None:
    """Only join registered pairs. Missing or contradictory terms must not fall back to a public listing."""
    if (set(root.source.evidence_urls) != {"application"} or root.source.layer not in {"1", "1.5"}
            or not re.search(r"\btuition (?:is )?covered by the project\b", root.text, re.I)):
        return None
    fields = _verified(row, root, application, profile) if application else {}
    if not fields:
        return replace(row, source_conflicts=[*row.source_conflicts, "Unconfirmed tuition, award or application terms."])
    sources = {**row.evidence_sources, **dict.fromkeys(fields, root.url)}
    for key in ("deadline", "deadline_evidence", "deadline_status", "application_link"):
        sources[key] = application.url
    excerpts = {**row.evidence_excerpts, "funding_scope": fields["funding_scope"]}
    return replace(row, **fields, evidence_sources=sources, evidence_excerpts=excerpts)
