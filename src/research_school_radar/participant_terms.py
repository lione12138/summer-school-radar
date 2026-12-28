"""Literal terms of participation on a single dated, registered call."""
from __future__ import annotations

from datetime import date
import re

from .attendance import _ADMIN
from .date_extraction import _all_deadlines
from .edition_links import registered_single_page, visible_programme_html
from .eligibility import admission_section
from .models import Page
from .utils import clean_space

_AMOUNT = r"(?:[$£€]|USD |EUR |GBP )[1-9]\d*(?:,\d{3})*(?:\.\d{1,2})?"
_PAYMENT = re.compile(
    rf"\b(?:Accepted|Admitted) (?:students|participants) (?:will )?receive "
    rf"(?:(?:approximately )?{_AMOUNT} per week for \w+ weeks in financial support\."
    r"(?: (?:Summer )?housing is available [^.]{5,180}\. Accepted students are responsible for "
    r"housing, room and board costs\.)?"
    rf"|an? {_AMOUNT} payment, free housing, and reimbursement for round-trip travel expenses\."
    r"(?: You arrange for your own [^.]{2,90}\.)?)", re.I,
)
_WAGE = re.compile(
    rf"\bCompensation (?:Successful|Accepted) (?:candidates|students|applicants) will receive "
    rf"{_AMOUNT} per hour(?: \(based on \d+(?:\.\d+)? hour work week\))? "
    r"for the duration of the program(?:me)?(?=\.| Requirements\b|$)", re.I,
)
_RESIDENCE = re.compile(
    r"\bParticipants are given a university residence hall room(?: \([^)]{1,40}\))? and a "
    rf"(?:modest )?living allowance of {_AMOUNT} for the [\w-]+ program(?:me)?(?: \([^)]{{1,60}}\))?\. "
    rf"Travel reimbursements up to {_AMOUNT} for flights and {_AMOUNT} for those driving "
    r"personal vehicles to (?P<town>[A-Z][a-z]+(?: [A-Z][a-z]+){0,2}) are provided\."
)
_HOST_PAYS = re.compile(
    r"\b(?:(?!Open |Close |Cost )[A-Z][\w'-]+ ){1,4}University will pay for lodging, instruction, and course materials\."
    r"(?: A limited amount of travel support is available for [^.]{5,240}\.)?"
)
_GRANT = re.compile(
    r"\b(?:This year again, )?[A-Z][\w-]+ will offer (?:several|a limited number of) grants "
    r"covering all or part of the registration fee\. They will be awarded on the basis of [^.]{3,170}\."
)
_LIMIT = re.compile(
    r"\b(?:only|if|unless|might|optional|depending on|subject to|previous(?:ly)?|formerly|"
    r"last (?:year|summer)|past (?:year|participants)|not|never|example|restricted to|"
    r"limited to|no longer|discontinued|withdrawn|stipends? (?:are )?unavailable)\b", re.I,
)
_CONFLICT = re.compile(
    r"\b(?:no (?:stipends?|funding|grants?)|(?:funding|grants?|stipends?|payments?|housing|awards?|support) "
    r"(?:are |is |will be )?(?:not (?:offered|available|guaranteed|provided)|withdrawn|unavailable|"
    r"subject to|limited to)|(?:grants?|financial aid) (?:deadline|applications? (?:close|due))|"
    r"(?:award|support|funding|stipend|payment|grant)s? (?:is |are |will be )?"
    r"(?:no longer|discontinued|restricted to|only for|only available|available only|has been withdrawn))\b", re.I,
)
_REMOTE = re.compile(
    r"\b(?:hybrid|blended|remote(?:ly)?|virtual(?:ly)?|webinar|distance learning|"
    r"(?:held|take place|delivered|taught|offered|fully|entirely|exclusively|partly|also|only) online|"
    r"online(?:[- ]only| participation| attendance| course| program(?:me)?| school))\b", re.I,
)


def _award(text: str) -> dict:
    if _CONFLICT.search(text):
        return {}
    matches = [m for pattern in (_PAYMENT, _WAGE, _RESIDENCE, _HOST_PAYS, _GRANT)
               for m in pattern.finditer(text)]
    if len(matches) != 1:
        return {}
    match, = matches
    before = text[max(0, match.start()-120):match.start()]
    context = before.rsplit(". ", 1)[-1]
    if (re.search(r"\b(?:previous|last year|last summer|formerly|past (?:year|edition)|"
                  r"only (?:selected|some)|funding is conditional)\b", before, re.I)
            or _LIMIT.search(context) or re.search(r"\b20\d{2}\b", context)
            or re.search(r"\b20\d\d (?:support|stipends?|awards?|funding|benefits?)\b", before, re.I)
            or re.match(r"\s*(?:(?:this (?:is |applies )?)?only (?:if|to|for)|restricted to|limited to|"
                        r"provided that|subject to|if eligible|for selected)\b",
                        text[match.end():], re.I)):
        return {}
    quote = match[0]
    result = {}
    if match.re is _WAGE:
        types = ["salary"]
    elif match.re is _GRANT:
        types = ["registration grant"]
    elif match.re is _HOST_PAYS:
        types = ["accommodation support"]
        if "travel support" in quote:
            types.append("travel grant")
    else:
        types = ["stipend"]
        if match.re is _RESIDENCE or "free housing" in quote.lower():
            types.extend(["accommodation support", "travel grant"])
        if (match.re is _RESIDENCE and not _REMOTE.search(_ADMIN.sub(" ", text))
                and not re.search(r"\boptional housing\b", text, re.I)):
            # Match the cohort's university room assignment and paid journey
            # to the named town. A single mentor's teaching mode cannot apply
            # to a whole cohort.
            town = re.escape(match["town"])
            places = set(re.findall(rf"\b{town}, [A-Z]{{2}}(?= \d{{5}}\b)", text))
            if len(places) == 1 and re.search(r"\bParticipants in the [\w-]+ program(?:me)? work "
                                             r"under faculty guidance\b", text):
                result.update(location=places.pop(), mode="in-person", mode_evidence=quote)
    return dict(result, funding_available=True, funding_type=types, funding_evidence=quote, funding_scope=quote)


def _fees(text: str) -> dict:
    # Keep both the early and standard rates. A consortium price or an
    # external payer must not determine the generally available price.
    prices = re.findall(
        r"\bTuition fee for the [^.:]{2,75}school: (Early bird until \d+ \w+ [–-] \d+ EUR "
        r"Standard fee from \d+ \w+ [–-] \d+ EUR)(?: (Tuition fee for [^.:]{2,85}students: "
        r"Early bird until \d+ \w+ [–-] \d+ EUR Standard fee from \d+ \w+ [–-] \d+ EUR))?", text, re.I,
    )
    if len(prices) == 1:
        regular, special = prices[0]
        fee = f"{regular} {special}".strip()
        return dict(fee=fee, fee_evidence=fee)
    inclusive = list(re.finditer(
        r"\bRegistration fee\s*: ?\d+ € The fee covers accommodation and meals [^.]{1,150}\. "
        r"Travel costs are the participants['’] responsibility\.", text, re.I))
    if len(inclusive) == 1:
        return dict(fee=inclusive[0][0], fee_evidence=inclusive[0][0])
    week = list(re.finditer(r"\bregistration fee for the full week is (CHF ?\d+)(?:\.-)?\.(?!\d)", text, re.I))
    if len(week) == 1:
        return dict(fee=week[0][1], fee_evidence=week[0][0])
    return {}


def _hybrid_terms(text: str) -> dict:
    """Require the onsite price and application condition in the hybrid notice."""
    venues = list(re.finditer(
        r"\bVenue: Hybrid Online \([^)]{1,30}\) In-person \(([\w '-]+, [\w '-]+)\)", text, re.I))
    costs = list(re.finditer(
        r"\bParticipation in the course online is \$\d+ \(USD\)\. In person attendance is (\$\d+ \(USD\)) "
        r"Scholarships (Participants wishing to attend physically are required to [^.]{5,150}\. "
        r"A limited number of scholarships are available\. These scholarships are awarded on a "
        r"(?:very )?competitive basis\.)", text, re.I))
    if len(venues) != 1 or len(costs) != 1 or re.search(
            r"\b(?:in.person|on.site|scholarship\w*)(?: attendance| places| applications)? "
            r"(?:is |are )?(?:closed|cancelled|unavailable|full|deadline)\b", text, re.I):
        return {}
    venue, cost = venues[0], costs[0]
    return dict(location=venue[1][0].upper() + venue[1][1:],
                mode_evidence=venue[0], mode="hybrid", fee=cost[1], fee_evidence=cost[0][:cost.end(1)-cost.start()],
                funding_type=["scholarship"], funding_available=True, funding_evidence=cost[2],
                funding_scope=cost[2])


def _course_header(page: Page, span: str) -> dict:
    """Reconcile a course heading and the neighbouring schedule with the registered title."""
    if ("Practical Course" not in page.source.name or not registered_single_page(page)
            or "Travel grants and registration fee waivers" not in page.text):
        return {}
    doc = visible_programme_html(page)
    headings = doc.select("h1")
    if len(headings) != 1:
        return {}
    heading, = headings
    label, schedule = heading.find_previous_sibling(), heading.find_next_sibling()
    if not label or label.name not in {"h2", "h3", "p"} or not schedule or schedule.name != "p":
        return {}
    host = re.fullmatch(r"([A-Z][A-Z0-9-]{1,14}) Practical Course", clean_space(label.get_text(" ")))
    title = clean_space(heading.get_text(" "))
    line = clean_space(schedule.get_text(" "))
    dates, _, place = line.partition(" | ")
    if (not host or not title or title != page.title or dates != span
            or f"{host[0]} on {title}".casefold() != page.source.name.casefold()
            or f"{host[0]} {title} {line}" not in page.text
            or not re.fullmatch(r"[^\W\d_][\w.' -]+(?:, [^\W\d_][\w.' -]+){1,2}", place)
            or _REMOTE.search(place) or "online" in place.casefold()):
        return {}
    # Do not truncate an award at "available": the next sentences can
    # restrict *both* benefits to a competitively selected subset.
    award = re.compile(
        r"Travel grants and registration fee waivers are available for participants\. "
        r"Selection of awardees is handled directly by the organi[sz]ers\. "
        + re.escape(host[1]) + r" travel grants and registration fee waivers are allocated on the basis of "
        r"the quality of the submitted abstract\."
        r"(?: Applicants do not need to apply separately for these but should indicate on the "
        r"registration form if they wish to be considered\.)?"
    )
    body = clean_space(doc.get_text(" "))
    matches = award.findall(body)
    if len(matches) != 1 or matches[0] not in page.text or _CONFLICT.search(body):
        return {"source_conflicts": ["Unconfirmed travel grant and fee waiver terms."]}
    return dict(title=f"{host[0]}: {title}", organizer=host[1], location=place,
                funding_type=["travel grant", "fee waiver"], funding_available=True,
                funding_evidence=matches[0], funding_scope="")


def participant_terms(page: Page, period: tuple[date, date, str]) -> dict:
    if not page.source.programme_key or page.stale_if_error or page.source.layer == "discovery":
        return {}
    text = page.text
    start, end, span = period
    deadlines = _all_deadlines(text, start)
    if len(deadlines) != 1 or not deadlines[0][0] <= start <= end:
        return {}
    terms = {**_award(text), **_fees(text)}
    if not any(field.startswith("funding_") for field in terms):
        terms.update(_course_header(page, span))
    if audience := admission_section(text):
        terms["eligibility"] = audience
    if re.search(r"\bhybrid\b", text, re.I):
        return {**terms, **_hybrid_terms(text)}
    # An archived postponement and registration refund terms are not
    # evidence about the venue of this year's course.
    notice = re.sub(r"\bRegistrations cancelled (?=(?:before )?\d)", "", text)
    notice = re.sub(r"\b(20\d\d) postponed to (20\d\d)\b",
                    lambda m: "" if int(m[1]) < int(m[2]) < start.year else m[0], notice)
    notice = _ADMIN.sub(" ", re.sub(r"\bonline shop\b", " ", notice, flags=re.I))
    if not (_REMOTE.search(notice) or re.search(r"\b(?:online|postponed|cancell?ed|tentative)\b", notice, re.I)):
        places = list(re.finditer(
            rf"\b{re.escape(span)}, (University of [A-Z][\w'-]+)(?= (?:[A-Z]|[.!?])|[.!?]|$)"
            r"|\b(?:Summer|Winter|Spring|Autumn) School takes place in ([A-Z][\w'-]+), "
            r"[^.]{1,90}\bin (?:western |eastern |northern |southern )?([A-Z][\w'-]+)\b", text,
        ))
        if len(places) == 1 and re.search(r"\b(?:summer|winter|spring|autumn) school\b", text, re.I):
            place, = places
            terms.update(location=place[1] or f"{place[2]}, {place[3]}", mode="in-person", mode_evidence=place[0])
    return terms
