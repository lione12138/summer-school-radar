"""Use a registered FAQ to verify the calendar, award and eligibility of a campus placement."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _NAMED_DATE, _WEEKDAY, _jsonld_events, _safe_parse_date
from .edition_links import _links, _visible_content
from .evidence import record_origin
from .linked_placement import _main, _period, _placement, _text
from .models import Candidate, Page
from .stipend_terms import RESIDENT_PAY
from .urls import safe_external_url


_SPAN = re.compile(
    rf"The program will begin on ({_WEEKDAY}), ({_NAMED_DATE}), when participants move into their housing, "
    rf"and end on ({_WEEKDAY}), ({_NAMED_DATE})\."
)
_CALL = re.compile(
    rf"([A-Z]{{2,10}}) Application Applications are now open for Summer (20\d{{2}}), "
    rf"with a deadline of ({_NAMED_DATE})\."
)
_STOP = re.compile(
    r"\b(?:cancelled|canceled|postponed|pending|tentative|subject to change|no longer|suspended|"
    r"remote|online.only|hybrid|tuition|fees?|not (?:covered|included|guaranteed|available)|"
    r"self-funded|unpaid|application portal|must pay|responsible for (?:travel|housing|tuition)|"
    r"apply by|application deadline (?:is|extended)|extended to|"
    r"applications? (?:(?:are|now|will|have|been) )*(?:close[sd]?|due|open|ended))\b|[$€£]", re.I,
)


def _questions(page):
    """Treat a collapsed answer as readable only when its own visible button identifies it."""
    doc = BeautifulSoup(page.html, "html.parser")
    if _jsonld_events(page.html) or len(doc.select("main")) != 1:
        return {}
    pairs = []
    for region in doc.select('main [role="region"][aria-labelledby]'):
        key = region["aria-labelledby"]
        button = region.find_previous_sibling()
        if (not key or not button or button.name != "button" or button.get("id") != key
                or button.has_attr("disabled") or len(doc.find_all(id=key)) != 1
                or region.has_attr("hidden") or region.has_attr("aria-hidden")
                or button.get("aria-expanded") != "false" or region.get("data-state") != "closed"):
            return {}
        wrappers = region.select('[aria-hidden="true"][inert]')
        if len(wrappers) != 1:
            return {}
        del wrappers[0]["aria-hidden"]
        pairs.append((button, region))
    _visible_content(doc)
    answers = {}
    for button, region in pairs:
        if not button.parent or not region.parent:
            return {}
        question = _text(button).removeprefix("Q: ")
        reply = re.sub(r"^A[:.] ", "", _text(region))
        if not question or question in answers or not reply or reply not in page.text:
            return {}
        answers[question] = reply
    return answers


def _portal(body, label):
    urls = [a["href"] for a in body.select("a[href]:not([disabled]):not([aria-disabled=true])")
            if _text(a) == label]
    if len(urls) == 1 and safe_external_url(urls[0]) and urlsplit(urls[0]).scheme == "https":
        return urls[0]
    return ""


def placement_faq(root: Page, application: Page, details: Page, faq: Page, profile: dict) -> Candidate | None:
    home, guide, about = map(_main, (root, application, details))
    if (not home or not guide or not about or not root.source.name.endswith(root.title)
            or not root.title.endswith("Research Internship Program")
            or any(root.title not in p.text for p in (application, details, faq))):
        return None
    peers = {"about": details.url, "faq": faq.url, "how to apply": application.url}
    for label, url in peers.items():
        if ({u.rstrip("/") for u, name in _links(root, soup=home) if name == label} != {url.rstrip("/")}
                or not url.startswith(root.url.rstrip("/") + "/")):
            return None
    answers = _questions(faq)
    schedule = answers.get("When is the program scheduled?", "")
    payment = answers.get("What type of support is available to participants?", "")
    span = _SPAN.fullmatch(schedule)
    pay = RESIDENT_PAY.fullmatch(payment)
    calls = list(_CALL.finditer(_text(home)))
    if not span or not pay or pay["weeks"] != "10" or len(calls) != 1:
        return None
    dates = _period(*span.groups(), int(pay["weeks"]))
    call = calls[0]
    due = _safe_parse_date(call[3])
    if not dates or not due or due.year != dates[0].year or str(due.year) != call[2]:
        return None
    portal = _portal(home, "Apply to " + call[1])
    due_day = f"{due:%B} {due.day}"
    clocks = re.findall(r"\b(?:0?[1-9]|1[0-2]):[0-5]\d [AP]M deadline\b", _text(guide))
    if (not portal or portal != _portal(guide, "online application") or len(clocks) != 1
            or not re.search(rf"Completed online application by {due_day}(?:st|nd|rd|th)?, {clocks[0]}\b", _text(guide))
            or "ten-week research internship" not in _text(home)):
        return None
    body = _text(about)
    host = re.search(re.escape(root.title + f" ({call[1]}) at the ") + r"(University of [\w ]+? School of Medicine) for a ten-week", body)
    project = re.search(r"\bAn immersive, ten-week, hands-on research experience [^.]{5,140} under the guidance of a faculty member\.", body)
    campus = re.search(r"Housing on [A-Z]{2,10} Grounds, within easy walking distance to the research facilities "
                       r"and the Health System\. Roundtrip travel to ([A-Z][\w -]{2,48})\.", body)
    if not host or not project or not campus or not root.source.name.startswith(host[1].removesuffix(" School of Medicine") + " "):
        return None
    audience = answers.get("What are the eligibility requirements for the program?", "")
    exceptions = [answer for question, answer in answers.items() if "international student" in question]
    recent = answers.get("I have graduated from college recently. Am I still eligible to apply?", "")
    insurance = answers.get("Is Health Insurance required to participate in the program?", "")
    requirement = "Be an undergraduate college student Be a U.S. citizen or hold a permanent resident visa"
    if (requirement not in body or requirement not in audience or f"consideration for {call[1]}" not in audience
            or not recent.startswith("Recent degree recipients are eligible.") or "must have health insurance" not in insurance
            or len(exceptions) != 1 or "limited number" not in exceptions[0]
            or "international students can be considered." not in exceptions[0]):
        return None
    rest = " ".join(p.text for p in (root, details, application, faq)).replace(payment, "", 1).replace(call[0], "", 1)
    rest = re.sub(r"Access to the [A-Z]{2,10} athletic facilities for a nominal fee\.", "", rest)
    editions = re.sub(r"© 20\d\d\b", "", rest)
    if _STOP.search(rest) or set(re.findall(r"\b20\d\d\b", editions)) != {call[2]}:
        return None
    row = _placement(root, application, profile, dates=dates, due=due,
                     organizer=host[1], location=campus[1], mode_evidence=campus[0],
                     eligibility="\n\n".join((audience, exceptions[0], recent, insurance)),
                     summary=project[0], duration_evidence=schedule, funding_evidence=payment, deadline_evidence=call[0])
    if row:
        row.funding_type.append("housing")
        for field in ("duration", "eligibility", "funding"):
            record_origin(row, field, faq.url)
        for field in ("location", "mode", "summary", "organizer"):
            record_origin(row, field, details.url)
        row.programme_key = root.source.programme_key
        row.evidence_excerpts["eligibility"] = audience
    return row
