"""Reconcile a registered school's course sheet, teaching venue and repeated fee block."""
from __future__ import annotations

import re

from .attendance import _ADMIN, _CONFLICT, _DENIAL, _PLACE
from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events
from .edition_links import _links, registered_single_page
from .models import Page, ProgrammeSession
from .utils import clean_space, sanitize_location


_VENUE = re.compile(
    r"(?P<scope>The|Each session of the) Summer School will be activated with at least ([1-9]\d*) students\. "
    r"The maximum number of participants( for each session)? is set to ([1-9]\d*) students\. "
    rf"(?P<campus>The Summer School will be held on campus,? in (?P<city>{_PLACE}), at "
    r"[A-ZÀ-ÖØ-Þ][\w’' -]{2,90}, [\w’' -]{2,75}, \d{1,4}(?: ?\.)?)"
    r"(?: (?P<distance>The program will be activated also in distance learning mode \(TEAMS platform\)\.))?(?= Aim )"
)
_FEES = re.compile(
    r"Tuition f\s?ees: ([1-9]\d{0,4})€"
    r"(?: Other costs: ([1-9]\d{0,4})€ (?:for didactic materials?|\(for didactic materials?\)))?"
)
_BLOCK = re.compile(
    r"\b(?:withdrawn|on hold|suspended|unconfirmed|TBC|TBA|fully booked|closed|sold out|"
    r"available seats|seats remain|until full|subject to availability|waiting list|"
    r"alternative dates?|provisional|tentative|subject to change|waiv\w*|scholarships?|"
    r"grants?|discounts?|early bird|bursar\w*|funding|financial support|additional (?:costs?|charges?)|"
    r"reduced fees?|online-only|from home|distance teaching|in previous years|as an example|"
    r"sample (?:course|schedule)|venue (?:changed|pending)|applications? (?:withdrawn|ended))\b", re.I,
)


def _check_text(text: str, venue: re.Match) -> str:
    """Exclude only the confirmed alternative and syllabus citations from conflict checks."""
    if not venue["distance"]:
        return text
    before, day, syllabus = text[:venue.start()].partition("The program of the school is the following: DAY 1 ")
    syllabus = re.sub(r"((?:\(|; )[A-Z][\w'’-]+ et al\., )20\d\d(?=, [A-Z][a-zA-Z]{1,24}[;)])", r"\1YYYY", syllabus)
    syllabus = re.sub(r"\bhybrid networks\b", "sensor networks", syllabus)
    return before + day + syllabus + text[venue.start():venue.start("distance")] + text[venue.end():]


def _charges(text: str):
    # Use the two independently labelled statements, never the cheapest
    # price. The optional second line represents a separate materials cost.
    prices = list(_FEES.finditer(text))
    if len(prices) != 2 or prices[0].groups() != prices[1].groups():
        return None
    first, second = prices
    if (not text[:second.start()].endswith("Fees ") or not text[second.end():].startswith(" Pay fees ")
            or "Please pay only after receiving the admission letter" not in text[second.end():]):
        return None
    rest = _FEES.sub("", text)
    # These charges apply only to refunds. Do not mask course cancellations.
    body, _, policy = rest.partition("REFUND POLICY:")
    policy = re.sub(r"Approved refunds will be subject to a processing/administrative fee of \d+ €\.", "", policy)
    policy = re.sub(r"A \d+ euro cancellation fee will always be applied to the reimbursement of registered students"
                    r" who request to cancel their registration\.", "", policy)
    policy = policy.replace("Cancellation by Participant: no refunds", "no refunds")
    policy = policy.replace("Cancellation by the Organizers: in the unlikely event", "in the unlikely event")
    policy = policy.replace("in the unlikely event that the Summer School is canceled by the organizers", "")
    # A syllabus may refer to computational screening as a scientific subject.
    body = re.sub(r"(?i)(molecular dynamics(?: simulations)?(?:, and)? )virtual screening\b",
                  r"\1screening", body)
    rest = body + " " + policy
    if (re.search(r"\b(?:registration fees?|course fees?|participant fees?)\b", body, re.I)
            or re.search(r"[€£$]|\b(?:other costs?|EUR|euros?|USD|GBP)\b", rest, re.I)
            or _CONFLICT.search(_ADMIN.sub(" ", rest))):
        return None
    return first


def _eligibility(text: str) -> str:
    if text.count("Application Admission ") != 1:
        return ""
    criteria = re.search(r"\bWho can apply ((.{8,2000}?) Application (Admission [Rr]equirements .{3,550}?)) "
                         r"Required [Dd]ocuments\b", text)
    if not criteria:
        return ""
    complete, audience, admission = criteria.groups()
    if len(complete) <= 980:
        return complete
    # An extended introduction may repeat the formal list of eligible groups.
    # Keep the complete requirements, never a truncated or conditional audience.
    if (re.search(r"\b(?:only|must|cannot|not|no|limited|restricted|exclusively|except|require\w*|"
                  r"mandatory|prerequisites?|eligible|ineligible|residency|citizenship)\b", audience, re.I)
            or not re.search(r"\b(?:students|researchers|trainees|professionals|graduates)\b", admission, re.I)
            or re.search(r"\b(?:above|previous|who can apply|as described|see also)\b", admission, re.I)):
        return ""
    return admission


def campus_course(page: Page, doc, text: str) -> dict:
    if (not registered_single_page(page) or _jsonld_events(page.html) or len(doc.select("h1")) != 1
            or text.count("REFUND POLICY:") > 1 or text.count("Who can apply ") > 2
            or _BLOCK.search(text) or text.count("will be held on campus") != 1
            or text.count("Period:") != 1 or text.count("Deadline:") != 1):
        return {}
    venue = _VENUE.search(text)
    if (not venue or int(venue[2]) > int(venue[4]) or sanitize_location(venue["city"]) != venue["city"]
            or _DENIAL.search(text[max(0, venue.start()-55):venue.start()].rsplit(".", 1)[-1])):
        return {}
    distance = venue["distance"] or ""
    # A second attendance clause can limit the on-site option to specific days.
    if distance and re.search(r"\b(?:campus|in[- ]person|on[- ]?site|classroom|offline|extra fees?|"
                              r"additional fees?|conditional on)\b", text[:venue.start()] + text[venue.end():], re.I):
        return {}
    paragraphs = {clean_space(p.get_text(" ")) for p in doc.select("p")}
    checked = _check_text(text, venue)
    price = _charges(checked)
    if (not price or venue["campus"] not in paragraphs
            or (distance and (distance not in paragraphs or price[2]))):
        return {}
    head = text[:price.start()]
    periods = _date_ranges(head)
    calls = _all_deadlines(text)
    if len(calls) != 1 or len(periods) not in (1, 2) or (distance and len(periods) != 1):
        return {}
    due, proof = calls[0]
    start, end = periods[0][0], periods[-1][1]
    if (due >= start or end.year != start.year or set(re.findall(r"\b20\d\d\b", checked)) != {str(start.year)}
            or str(start.year) not in proof or proof not in head):
        return {}
    split = len(periods) == 2
    span = f"1st Session: {periods[0][2]} 2nd Session: {periods[1][2]}" if split else periods[0][2]
    if (f"Period: {span} {proof} Program Intensity: Full-time" not in head
            or split != bool(venue[3]) or split != (venue["scope"] != "The")
            or (split and periods[0][1] >= periods[1][0])
            or any(quote not in head for _, _, quote in _date_ranges(text.partition("REFUND POLICY:")[0]))):
        return {}
    criteria = _eligibility(text[venue.end():])
    if (not criteria
            or "Application has to be submitted via " not in text
            or len({url for url, label in _links(page, soup=doc) if label == "how to apply page"}) != 1
            or any(q not in page.text for q in (venue[0], price[0], criteria, span, proof))):
        return {}
    sessions = [ProgrammeSession(f"Session {i}", a, b) for i, (a, b, _) in enumerate(periods, 1)] if split else []
    total = int(price[1]) + int(price[2] or 0)
    return dict(mode="hybrid" if distance else "in-person", location=venue["city"], mode_evidence=venue[0],
                attendance_quote=venue[0],
                start_date=start, end_date=end,
                sessions=sessions, duration_evidence=span, labelled_period=True, deadline=due, deadline_evidence=proof,
                fee=f"€{total}", fee_eur=float(total), fee_evidence=price[0], eligibility=criteria,
                funding_available=None, funding_type=[], funding_scope="", funding_evidence="", application_link=page.url)
