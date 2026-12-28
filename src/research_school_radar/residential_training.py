"""Reconcile a residential field course or seasonal institute with its own call."""
from __future__ import annotations

import re
from urllib.parse import urljoin

from .attendance import _ADMIN
from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events
from .edition_links import registered_single_page
from .fee_extraction import _PRICE, _fee_currency
from .models import Page
from .participant_terms import _CONFLICT
from .urls import safe_external_url
from .utils import clean_space


_EXCLUDE = re.compile(
    r"\b(?:remote|hybrid|virtual|cancelled|postponed|sold out|fully booked|"
    r"(?:applications?|registration) (?:are |is |now )*(?:closed|suspended)|"
    r"(?:optional|offsite) (?:stay|attendance)|(?:session|track|cohort) [a-z0-9]|"
    r"(?:scholarships?|funding) (?:are |is )?(?:not|no longer|unavailable)|"
    r"no (?:scholarships?|financial aid)|(?:fees?|prices?) (?:may change|subject to change))\b", re.I,
)


def _institute(page: Page, text: str, title: str, span: str, year: int) -> dict:
    name, _, host = page.title.partition(" - ")
    if (not re.fullmatch(rf"{year} (?:Summer|Winter|Spring|Autumn) Research Institute", name)
            or not host or not host.endswith(" Institute") or f"{name} {title} {span} | " not in text
            or name[5:] not in page.source.name or "invites researchers" not in text
            or "Participants will " not in text):
        return {}
    place = re.search(re.escape(span) + r" \| ([A-Z][\w' -]{2,60} Institute, [A-Z][\w -]{2,45}?)"
                      r"(?= (?:Learn more and apply|Apply now) )", text)
    # Keep both participation rates. A research grant mentioned elsewhere
    # on the page does not pay for attendance at this event.
    rates = re.search(rf"({_PRICE}) for ([A-Z][a-z]+) Participants ({_PRICE}) for ([A-Z][a-z]+) Participants\b", text)
    support = re.search(r"\b[Ss]cholarship funding is available [^.]{1,160}\. "
                        r"Scholarship awards will be made available to help with registration and travel costs\. "
                        r"Applicants may apply [^.]{1,80}\.", text)
    overview = re.search(rf"\bThe {year} [\w& -]{{1,70}} Research Institute [^.?!]{{10,420}}\.", text)
    audience = re.search(r"\bApplicants must apply to one of two categories of participants: .{1,920}?"
                         r"(?= We welcome| Registration Fees)", text)
    if (not place or f"Venue : The {place[1]}" not in text or f"{name} will be held at " not in text
            or not rates or rates[2] == rates[4] or _fee_currency(rates[1]) != _fee_currency(rates[3])
            or len(re.findall(_PRICE, page.text)) != 2 or not support
            or not overview or not audience or not all(f"{label} :" in audience[0] for label in (rates[2], rates[4]))):
        return {}
    fees = re.search(r"\bThe fee covers all program fees, room [^£$€]{1,460}" + re.escape(rates[0]), text)
    if not fees or not all(m[0] in page.text for m in (fees, audience, overview)):
        return {}
    # Keep labelled rates for the fee options parser and the unmodified
    # fee quotation (including room, board and personal travel) for audit.
    fee = re.sub(r"[$£€]", lambda m: _fee_currency(m[0]) + " ", rates[0])
    return dict(title=f"{name}: {title}", organizer=host, location=place[1],
                mode_evidence=place[0], fee=fee, fee_evidence=fees[0], summary=overview[0],
                eligibility=audience[0], topic_text=f"{title} {overview[0]}",
                funding_evidence=support[0], funding_type=["scholarship"])


def _field(page: Page, text: str, title: str, span: str) -> dict:
    if not re.search(r"\bindependent research projects?\b", text, re.I):
        return {}
    standard = re.search(rf"\bThe (?:course|program) fee is ({_PRICE}(?: USD)?)", text)
    if not standard or "This covers " not in text:
        return {}
    fee = standard[1]
    if f"Course Dates: {span} Location:" in text and "Field Course" in title:
        place = re.search(r"Location: ([A-Z][\w -]{2,65}, [A-Z][\w -]{2,35}) Application Deadline:", text)
        support = re.search(r"\bAll successful [^.]{1,100}can apply for [^.]{1,95}scholarship[^.]{0,50}\. "
                            r"[^.]{1,65}applicants may apply for a limited number of [^.]{1,50}scholarships\. "
                            r"These can cover [^.]{1,200}\.", text)
        host = page.title.partition(" - ")[2]
        if (f"Price : {fee}" not in text or "field exercises" not in text or not host
                or not page.source.name.startswith(host + " ")):
            return {}
    elif f"Program Dates: {span} Program Cost: {fee}" in text and "field research experience" in text:
        place = re.search(r"\btakes place at ([A-Z][\w -]{2,65}), a research station\b", text)
        support = re.search(r"\bA limited number of scholarships may be awarded [^.]{1,160}\. "
                            r"Scholarships can [^.]{1,130}program fee[^.]{1,140}\.", text)
        host = page.title.partition(" — ")[2]
        if (not page.title.startswith(title + " — ") or not host or not page.source.name.endswith(title)
                or "scientific mentorship" not in text or "each participant will develop" not in text):
            return {}
    else:
        return {}
    if not place or not support:
        return {}
    return dict(title=title, organizer=host, location=place[1], mode_evidence=place[0],
                fee=fee, fee_evidence=standard[0], funding_evidence=support[0], funding_type=["scholarship"])


def residential_training(page: Page, soup, text: str) -> dict:
    if (not registered_single_page(page) or _jsonld_events(page.html) or _EXCLUDE.search(page.text)
            or _CONFLICT.search(page.text) or page.title not in text):
        return {}
    body = _ADMIN.sub("", text)
    for link in soup.select("li.menu-item > a[href]"):
        label = clean_space(link.get_text(" "))
        if label in ("Online Learning", "Online Courses") and body.count(label) == 1:
            body = body.replace(label, "")
    body = body.replace("online meetings to prepare participants for field research", "")
    if re.search(r"\bonline\b", body, re.I):
        return {}
    periods, deadlines = _date_ranges(text), _all_deadlines(text)
    if (len(periods) != 1 or len(deadlines) != 1 or periods != _date_ranges(page.text)
            or deadlines != _all_deadlines(page.text)):
        return {}
    start, end, span = periods[0]
    due, cutoff = deadlines[0]
    if (not 0 < (start - due).days <= 365 or start.year != end.year or not 4 <= (end - start).days + 1 <= 42
            or not cutoff.lower().startswith("application") or cutoff not in text):
        return {}
    titles = [clean_space(h.get_text(" ")) for h in soup.select("h1")]
    if not titles or titles[1:] not in ([], ["Frequently Asked Questions"]) or not titles[0]:
        return {}
    try:
        links = {urljoin(page.url, a["href"]) for a in soup.select("a[href]")
                 if re.fullmatch(r"(?:learn more and )?apply(?: here| now)?!?", clean_space(a.get_text(" ")), re.I)}
    except ValueError:
        return {}
    if (len(links) != 1 or not safe_external_url(link := links.pop()) or not link.startswith("https://")
            or link == page.url or "#" in link):
        return {}
    fields = (_institute(page, text, titles[0], span, start.year) if "Research Institute" in page.title
              else _field(page, text, titles[0], span))
    if not fields or any(v not in page.text for k, v in fields.items() if k.endswith("_evidence")):
        return {}
    for match in re.finditer(r"\bDuration\s*: (\d+) days on site\b", text, re.I):
        if int(match[1]) != (end - start).days + 1:
            fields["source_conflicts"] = [f"Reconcile {span} with {match[0]}."]
    return dict(**fields, programme_confirmed=True, mode="in-person", deadline=due,
                deadline_evidence=cutoff, application_link=link, funding_available=True,
                funding_scope=fields["funding_evidence"])
