"""Student submission dates and participant support in registered research calls."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from .date_extraction import _NAMED_DATE, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import _usable, registered_single_page
from .financial_evidence import AWARD_RESTRICTION
from .models import Page
from .stipend_terms import WEEKS, participant_package
from .utils import clean_space


_CONFLICT = re.compile(
    r"\b(?:cancell?ed|postponed|closed|withdrawn|suspended|tentative|extended|no longer|"
    r"virtual|remote(?:ly)?|online|hybrid|unpaid|conditional|subject to (?:availability|funding)|"
    r"tuition|fees?|not (?:offered|covered|provided|available)|(?<!not )limited to|only (?:for|some|selected)|"
    r"previous (?:year|summer)|archived?|(?:applications?|admissions?) (?:open|close|due)|"
    r"apply by|(?:priority|early|additional|final|separate) deadline|multiple (?:sessions|cohorts)|"
    r"not guaranteed (?:to|for)|(?:funding|stipends?|housing|travel) (?:is |are )?(?:restricted|limited|not)|"
    r"at (?:their|your) own expense|only available|available only|"
    r"(?:students|participants) (?:must |will )?pay|(?:only|some) (?:students|participants))\b", re.I,
)
_ROW = re.compile(rf"({_NAMED_DATE}): (.+)", re.I)


def _text(node) -> str:
    return clean_space(node.get_text(" ")) if node else ""


def _support_fields(quote: str) -> dict:
    package = participant_package(quote)
    if not package:
        return {}
    labels = ["stipend", "housing"]
    if "travel" in package:
        labels.append("travel support")
    return dict(funding_available=True, funding_type=labels, funding_evidence=quote, funding_scope=quote)


def _portal(page, body, label, *, local=True):
    anchors = [a for a in body.select("a") if re.fullmatch(label, _text(a), re.I)]
    if (len(anchors) != 1 or anchors[0].has_attr("disabled")
            or anchors[0].get("aria-disabled", "").lower() == "true"):
        return ""
    target = urljoin(page.url, anchors[0].get("href", ""))
    if not _usable(target) or target == page.url:
        return ""
    if local and urlsplit(target).hostname != urlsplit(page.url).hostname:
        return ""
    return target


def _student_rows(body, text, start, title):
    """Read dates from individual list items. Never choose the last date in a flattened list."""
    lists = [ul for ul in body.select("ul,ol")
             if _text(ul.find_previous_sibling()).rstrip(":").casefold() == "application deadlines"]
    if len(lists) != 1:
        return {}
    rows = {}
    for item in lists[0].find_all("li", recursive=False):
        match = _ROW.fullmatch(_text(item))
        if not match or not (due := _safe_parse_date(match[1])) or not 0 < (start - due).days < 365:
            return {}
        description = match[2]
        if re.fullmatch(r"Deadline for (?:letters of recommendation|references)"
                        r"(?: submitted through the [A-Z ]+ application portal)?\.?", description):
            role = "reference"
        elif re.fullmatch(r"The [\w ()&-]{2,140} supplemental application\.?", description):
            role = "supplement"
        elif re.fullmatch(r"The [\w ()&-]{2,140} application and transcript\.?", description):
            role = "primary"
        else:
            return {}
        if role in rows or re.search(r"\b(?:optional|faculty|mentor|scholarship|waiver|grant)\b", description, re.I):
            return {}
        rows[role] = due, description
    if rows.keys() != {"primary", "supplement", "reference"}:
        return {}
    due, first = rows["primary"]
    rest = text.replace(_text(lists[0]), "", 1)
    if (rows["supplement"][0] != due or rows["reference"][0] < due
            or re.search(r"\b(?<!primary )deadline\b", rest, re.I)
            or any(_safe_parse_date(d) not in {due, start} for d in re.findall(_NAMED_DATE, rest, re.I))
            or any(d != due for d, _ in _all_deadlines(text, start))):
        return {}
    tags = re.findall(r"\(([A-Z]{2,12})\)", first)
    local = re.search(rf"{re.escape(title)} \(([A-Z]{{2,12}})\) supplemental application", rows["supplement"][1])
    route = re.search(r"\b(?:[Yy]our application [^.]{1,65}only after you have|You must have) "
                      r"submitted both [\w ()&-]{1,160} application and [\w ()&-]{1,120} supplemental application\b", text)
    if not tags or not route or tags[0] not in route[0] or not local or local[1] not in route[0]:
        return {}
    return dict(deadline=due, deadline_evidence=_text(lists[0]), provider=tags[0].lower(),
                code=local[1], application_quote=route[0])


def _joint_application(page, body, text, title, period):
    start, end, span = period
    if not (fields := _student_rows(body, text.replace(span, "", 1), start, title)):
        return {}
    provider, code = fields.pop("provider"), fields.pop("code")
    primary = _portal(page, body, r"[\w -]{2,36} online application\.?", local=False)
    supplement = _portal(page, body, rf"(?:[\w -]{{1,28}} )?{code} supplemental application")
    if (not primary or not supplement or primary == supplement
            or urlsplit(primary).hostname not in {provider + ".org", provider + ".edu"}):
        return {}
    intro = re.search(
        rf"\bThe Summer {start.year} [\w ()&-]{{0,70}}\b{code} is an? (\w+)[- ]week, on-campus experience at the "
        r"(University of [A-Z][\w'-]+(?: [A-Z][\w'-]+){0,3}), ([A-Z][\w'-]+(?: [A-Z][\w'-]+){0,3})\.", text,
    )
    supervised = re.search(r"\bParticipants are required to reside in [^.]{2,135}research projects, "
                           r"[^.]{1,110}\bmentors\.", text)
    audience = re.search(r"\bThe [^.]{1,80} is open to (?:all )?undergraduate students\b[^.]{0,160}\.", text)
    requirements = [_text(ul) for ul in body.select("ul") if re.match(r"Be citizens or permanent residents\b", _text(ul))]
    dates = [_text(p) for p in body.select("p") if span in _text(p) and f"{start.year} program dates" in _text(p)]
    award = [s for p in body.select("p") if (s := _text(p)).startswith(f"Students in the {title} ({code}) ")
             and " stipend " in s]
    if (not intro or not supervised or not 0 <= 7 * WEEKS.get(intro[1], 0) - (end - start).days - 1 <= 3
            or intro[2] not in fields["deadline_evidence"] or len(dates) != 1 or len(requirements) != 1
            or not 50 <= len(requirements[0]) <= 1000 or "full-time" not in requirements[0]
            or not audience or len(award) != 1 or text.count("$") != 1):
        return {}
    # Preserve the mandatory arrival without extending the academic period.
    offer = ". ".join(award[0].split(". ")[:2]).removesuffix(".") + "."
    if not offer.endswith(" " + intro[3] + ".") or not (support := _support_fields(offer)):
        return {}
    arrival = dates[0].partition(span)[2].lstrip(" .")
    notes = [intro[0], supervised[0], arrival, fields["application_quote"]]
    return dict(fields, **support, organizer=intro[2], mode="in-person", location=intro[3],
                mode_evidence=intro[0], attendance_quote=intro[0], selection_quote=requirements[0],
                eligibility=f"{requirements[0]}\n\n{audience[0]}", target_level="undergraduate",
                summary=" … ".join(filter(None, notes)), application_link=page.url)


def _proposal(page, body, text, title, period):
    start, _, span = period
    code = re.search(r"\(([A-Z][A-Za-z]{1,15})\)$", title)
    if not code or not page.title.startswith(title + " | "):
        return {}
    tag = code[1]
    call = re.fullmatch(
        rf"The {start.year} {tag} Program will take place from {re.escape(span)}\. "
        rf"(Applications will be accepted until ({_NAMED_DATE})\.)",
        next((_text(p) for p in body.select("p") if span in _text(p)), ""),
    )
    target = _portal(page, body, rf"Submit Your {tag} Proposal")
    offers = re.findall(rf"\b{tag} scholars will receive [^.]+\.", text)
    project = re.search(r"\bstudents [^.]{1,65}work with a faculty mentor [^.]{1,65}project proposal[^.]*\.", text)
    eligibility = re.search(r"Open to full-time, [^.]{1,80}\bundergraduates\b[^.]{1,160}\.", text)
    if (not call or not target or not project or not eligibility or len(offers) != 1
            or not (terms := _support_fields(offers[0]))
            or not (due := _safe_parse_date(call[2])) or not 0 < (start - due).days < 365
            or text.count("accepted until") != 1 or _all_deadlines(text, start)):
        return {}
    # Eligibility for on-campus students and the offer of housing do not establish delivery mode.
    return dict(terms, organizer=page.title.partition(" | ")[2], deadline=due, deadline_evidence=call[1],
                eligibility=eligibility[0], target_level="undergraduate", application_link=target,
                attendance_unconfirmed=True, summary=project[0], topic_text=title)


def student_call(page: Page, soup, text: str) -> dict:
    if (not registered_single_page(page) or not _usable(page.url) or _jsonld_events(page.html)
            or not urlsplit(page.url).hostname.endswith(".edu") or len(soup.select("main")) != 1):
        return {}
    body = soup.main
    content = _text(body)
    titles = [_text(h) for h in body.select("h1")]
    periods = _date_ranges(content)
    if (len(titles) != 1 or not re.search(r"\bSummer (?:Undergraduate )?Research\b", titles[0])
            or len(periods) != 1 or _date_ranges(text) != periods or _date_ranges(page.text) != periods):
        return {}
    start, end, span = periods[0]
    joint = "supplemental application" in content.lower() and "Application Deadlines" in content
    proposal = "Applications will be accepted until" in content and "for project supplies" in content
    if not (joint or proposal):
        return {}
    hold = dict(attendance_unconfirmed=True, funding_available=None, funding_type=[], funding_evidence="",
                funding_scope="", source_conflicts=["unverified student application or award terms"])
    if (joint == proposal or start.year != end.year or str(start.year) not in span
            or not 21 <= (end - start).days + 1 <= 112 or _CONFLICT.search(content.replace("online application", ""))
            or AWARD_RESTRICTION.search(content)
            or re.search(r"\b(?:closed|withdrawn|suspended|cancell?ed|postponed)\b", page.text, re.I)):
        return hold
    parser = _joint_application if joint else _proposal
    fields = parser(page, body, content, titles[0], periods[0])
    if not fields or any(part not in page.text for key in ("deadline_evidence", "funding_evidence", "eligibility",
                                                          "mode_evidence", "summary")
                         for part in re.split(r" … |\n\n", fields.get(key, ""))):
        return hold
    return fields
