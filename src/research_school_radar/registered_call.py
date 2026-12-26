"""Independent evidence from a registered single programme, never a search listing."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .models import Page
from .programme_scope import is_summer_research, research_cohort_evidence
from .urls import safe_external_url
from .utils import clean_space


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _cohort_table(soup: BeautifulSoup, page: Page, text: str) -> dict:
    """A single open call can share a page with office closures and prior cohorts."""
    if not (research_cohort_evidence(text) and len(soup.select("h1")) == 1) or _jsonld_events(page.html):
        return {}
    candidates = []
    for table in soup.select("table"):
        if "program period" not in _text(table).lower():
            continue
        rows = {}
        for tr in table.select("tr"):
            cells = tr.find_all(["th", "td"], recursive=False)
            if len(cells) != 2 or cells[0].name != "th":
                continue
            # A translated label can follow the English one in a separate span.
            label = clean_space(next(cells[0].stripped_strings, "")).lower().rstrip(":")
            if label in rows:
                return {}
            rows[label] = (_text(tr), _text(cells[1]))
        if {"program period", "application deadline"} <= rows.keys():
            status = table.find_previous_sibling()
            candidates.append((rows, _text(status) if status else ""))
    if len(candidates) != 1:
        return {}
    rows, status = candidates[0]
    if (not {"call", "eligibility"} <= rows.keys()
            or not re.search(r"\bopen call\b", status + " " + rows["call"][0], re.I)
            or re.search(r"\b(?:not|closed|cancelled|previous|postponed)\b", status + " " + rows["call"][1], re.I)
            or not all(quote in page.text for quote, _ in rows.values())):
        return {}
    period = _date_ranges(rows["program period"][1])
    deadlines = _all_deadlines(rows["application deadline"][0])
    if len(period) != 1 or len(deadlines) != 1 or re.search(r"\b(?:fully online|hybrid|virtual attendance)\b", text, re.I):
        return {}
    start, end, schedule = period[0]
    cutoff, quote = deadlines[0]
    if (start.year != end.year or cutoff > start or str(start.year) not in rows["call"][1]
            or re.search(r"\b(?:online|hybrid|cancelled|virtual|session [ab12])\b", rows["program period"][0], re.I)):
        return {}
    result = dict(title=_text(soup.h1), start_date=start, end_date=end, duration_evidence=schedule,
                  deadline=cutoff, deadline_evidence=quote, labelled_period=True,
                  eligibility=rows["eligibility"][1])
    if fee := rows.get("program fee"):
        if re.fullmatch(r"free(?: of charge)?(?:\s+無料)?", fee[1], re.I):
            result.update(fee="Free of charge", fee_eur=0.0, fee_evidence=fee[0])
    if housing := rows.get("accommodation"):
        match = re.match(r"(?:Designated )?accommodation will be provided free of charge (?:to students )?"
                         r"during the program(?:me)?\. All participants will be staying at this accommodation\.",
                         housing[1], re.I)
        if match and not re.search(r"\b(?:subject to|only if|limited to|except)\b", housing[1], re.I):
            # A separate merit award cannot turn mandatory housing into a cash grant.
            result.update(mode="in-person", mode_evidence=match[0], funding_available=True,
                          funding_type=["accommodation support"], funding_evidence=match[0])
            campus = re.search(r"\bresearch projects at [^.]{0,52}laboratories at the (University of [A-Z]\w+)\.", text)
            if campus and campus[1] in result["title"]:
                result["location"] = campus[1]
            # Only attach the expenses clause. A cash scholarship listed in
            # another section can have its own conditions and exclusions.
            expenses = re.search(r"\b(?:All )?[Oo]ther expenses must be covered by the participant[^.]{0,220}\.",
                                 rows.get("self-funded", ("", ""))[1])
            if expenses:
                result["funding_scope"] = expenses[0]
    return result


def _attendance(body: str, soup: BeautifulSoup, when: str) -> dict:
    """A named venue needs an event statement or a location next to the course dates."""
    if re.search(r"\b(?:online.only|fully online|hybrid|remote option|virtual attendance)\b", body, re.I):
        return {}
    patterns = (
        r"\b(?:[Ss]chool|[Cc]ourse) (?:will be held|will take place) at (?:the )?"
        r"(?P<venue>[A-ZÀ-ÖØ-Þ][^.;]{6,115}?)(?= from \w+ \d| \([a-z]+\)\.)",
        r"\bParticipants will receive (?:[^.]{1,120} and )?(?:apartment-style )?housing on the "
        r"(?P<venue>[A-Z][\w-]+(?: [A-Z][\w-]+){1,4} campus)\.",
        r"\bundergraduates [^.]{0,60}come to (?P<venue>[A-Z][a-z-]+(?: [A-Z][a-z-]+)?) "
        r"for an? (?:intense )?\w+-week session of guided [^.]{0,40}research projects",
    )
    for pattern in patterns:
        matches = list(re.finditer(pattern, body))
        if len(matches) == 1:
            match = matches[0]
            return dict(location=match["venue"], mode="in-person", mode_evidence=match[0])
    places = {}
    for node in soup.select("h1,h2,h3,strong,.subhead"):
        text = _text(node)
        if not text.startswith(when) or text not in body:
            continue
        place = text[len(when):].strip(" ,–—-")
        if (re.fullmatch(r"[A-ZÀ-ÖØ-Þ][\w’' -]{1,55}(?:, [A-Z][a-z -]+| \([A-Z][a-z -]+\))", place)
                or (node.br and re.fullmatch(r"[^.;:]{4,65}\d+, [^,.;:]{2,28}, [A-Z][a-z -]+", place))):
            places[place] = text
    if len(places) == 1:
        place, quote = next(iter(places.items()))
        return dict(location=place, mode="in-person", mode_evidence=quote)
    return {}


def _portal(page: Page, soup: BeautifulSoup, text: str, year: int) -> str:
    """Require the application instruction, literal address and link target to agree."""
    parent = urlsplit(page.url)
    links = set()
    for anchor in soup.select("a[href]"):
        url = safe_external_url(anchor["href"])
        if not url.startswith("https://") or _text(anchor).rstrip(" ↗") != url or url not in page.text:
            continue
        target = urlsplit(url)
        if target.username or target.port or target.query or target.fragment:
            continue
        prefix = text.partition(url)[0][-110:]
        if (re.fullmatch(r"https://www\.mathprograms\.org/db/programs/\d+/?", url)
                and prefix.endswith(f"apply to the {year} program at ")):
            links.add(url)
        if (parent.netloc.count(".") >= 2 and target.netloc == "application." + parent.netloc.split(".", 1)[1]
                and target.path == parent.path and target.path.strip("/")
                and re.search(r"\bOnline Application System(?: [^\x00-\x7f]+)? $", prefix)):
            links.add(url)
    return next(iter(links)) if len(links) == 1 else ""


def labelled_call(page: Page) -> dict:
    """Read only literal, visible claims. Never derive a year or location from a registry label."""
    if not page.html or page.stale_if_error or not page.source.programme_key or page.source.layer not in {"1", "1.5"}:
        return {}
    soup = BeautifulSoup(page.html, "html.parser")
    for node in soup.select("script, style, template, nav, footer, [hidden], [aria-hidden=true], del, s, noscript"):
        node.decompose()
    for node in soup.find_all(style=re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)):
        node.decompose()
    text = _text(soup)
    if "program period" in text.lower() and soup.select_one("table"):
        result = _cohort_table(soup, page, text)
        if result and (link := _portal(page, soup, text, result["start_date"].year)):
            result["application_link"] = link
        return result
    periods = _date_ranges(text)
    if len(periods) > 1:
        return {}
    result = _attendance(text, soup, periods[0][2]) if periods else {}
    place = re.search(r"\barrival in ([A-Z][a-z]{3,})\b", text)
    if place and f"own accommodation in {place[1]}." in text:
        result.setdefault("location", place[1])
    # The official call may set a general cutoff by email without a
    # 'deadline' heading. Only read an explicit, complete application date.
    instructions = list(re.finditer(
        r"\bApplications (?:have to|must|should) be (?:sent|submitted) by e-?mail"
        r"(?: \([^()]{1,160}\))? by ([A-Za-z]+ \d{1,2}, 20\d{2})\b", text, re.I,
    ))
    if len(instructions) == 1 and not _all_deadlines(text):
        if cutoff := _safe_parse_date(instructions[0][1]):
            result.update(deadline=cutoff, deadline_evidence=instructions[0][0])
    # Keep restrictions alongside support. A stand-alone reimbursement
    # sentence may sit inside a conditional bursary section.
    terms = re.search(r"\b(?:Bursaries|Travel grants|Financial support) (?:Applicants|Students|Participants) "
                      r"may be eligible for reimbursement\b.{1,800}?(?= How to apply\b)", text, re.I)
    if terms:
        result.update(funding_evidence=terms[0], funding_scope=terms[0])
    board = re.search(r"\bAdmitted students will be provided (?:hotel )?accommodation[^.]{0,110}\."
                      r"(?: Other [^.]{0,100}will not be covered\.)?", text, re.I)
    if board and not re.search(r"\b(?:if|may|subject to|except|only|limited)\b", board[0], re.I):
        result.update(funding_evidence=board[0], funding_available=True, funding_type=["accommodation support"])
    if (re.search(r"\bsummer academy\b", page.title, re.I)
            and re.search(r"\b(?:doctoral|research) students\b", text, re.I)
            and re.search(r"\b(?:applications?|how to apply)\b", text, re.I)):
        result["programme_confirmed"] = True
    if is_summer_research(text):
        if len(periods) == 1 and (link := _portal(page, soup, text, periods[0][0].year)):
            result["application_link"] = link
        if re.search(r"\bapplications must be submitted using [^.]{1,80}\bportal\s*,? "
                     r"which will (?:become available|open)\b", text, re.I):
            result["deadline_status"] = "not_open"
        host = re.search(r"\b(?:[Hh]osted by (?:the )?|[Tt]he )"
                         r"((?:University of |[A-Z]{2,} School of )[A-Z]\w+(?: (?:[A-Z]\w+|and)){0,6})"
                         r"(?= \([A-Z]+\)| invites undergraduates|,)", text)
        if host:
            result["organizer"] = host[1]
        entry = re.search(r"\bParticipants must be [^.]{0,40}U\.S\. citizens or permanent residents "
                          r"of the U\.S\. and currently enrolled in an undergraduate degree program "
                          r"at a U\.S\. college or university(?: \([^)]{1,150}\))?\."
                          r"(?: Note that students attending [^.]{1,95}outside of the U\.S\. are eligible if "
                          r"they are U\.S\. citizens or permanent residents of the U\.S\.)?", text)
        if entry:
            result["eligibility"] = entry[0]
    return result
