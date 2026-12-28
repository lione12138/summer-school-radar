"""Cross-check single-cohort schedules that do not use a calendar range."""
from __future__ import annotations

from datetime import date
import re

from bs4 import BeautifulSoup

from .date_extraction import (
    _NAMED_DATE, _WEEKDAY, _WEEKDAYS, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date,
)
from .financial_evidence import COHORT_STIPEND, COHORT_TRAVEL, PARTNER_WAIVER
from .models import Page
from .urls import safe_external_url
from .utils import clean_space


def _lab_dates(text: str, title: str) -> dict:
    """Keep the start and published number of weeks, without inventing a final day."""
    durations = re.findall(r"\bDuration:?\s+(\d{1,2}) weeks\b", text, re.I)
    starts = re.findall(rf"\b(?:Program(?:me)? starts|Start date):? ({_NAMED_DATE})", text, re.I)
    if (len(starts) < 2 or len(set(starts)) != 1 or len(durations) < 2
            or len(set(durations)) != 1 or not 3 <= int(durations[0]) <= 16):
        return {}
    start = _safe_parse_date(starts[0])
    if not start or not title.startswith(f"{start.year} "):
        return {}
    weekdays = re.findall(rf"{re.escape(starts[0])} \(({_WEEKDAY})\)", text, re.I)
    if any(w.lower() != _WEEKDAYS[start.weekday()] for w in weekdays):
        return {}
    period = re.search(rf"\bDuration:? {durations[0]} weeks (?:Program(?:me)? starts|Start date):? "
                       + re.escape(starts[0]), text, re.I)
    call = re.search(rf"\bApplication deadline:? ({_NAMED_DATE})\b", text, re.I)
    if not period or not call:
        return {}
    deadline = _safe_parse_date(call[1])
    if (not deadline or deadline >= start or {d for d, _ in _all_deadlines(text, start)} != {deadline}
            or any(_safe_parse_date(d) not in {deadline, start} for d in re.findall(_NAMED_DATE, text))
            or not re.search(r"\bComplete the application process by " + re.escape(call[1]) + r"\.", text)):
        return {}
    return dict(start_date=start, duration_days=int(durations[0]) * 7, labelled_period=True,
                duration_evidence=period[0], deadline=deadline, deadline_evidence=call[0])


def _lab(text: str, title: str, soup: BeautifulSoup) -> dict:
    if not re.search(r"\bsummer lab(?:oratory)?\b", title, re.I):
        return {}
    calendar = _lab_dates(text, title)
    mode = re.search(r"\bFormat:? In-person summer research\b", text, re.I)
    placement = re.search(r"\bJoin (?:a|an) ([\w -]{2,50}) research group [^.]{5,90}\. "
                          r"Work under the guidance of faculty members[^.]{0,210}\.", text)
    location = re.search(r"\bResearch Experience in ([A-Z][\w'-]*(?: [A-Z][\w'-]*){0,2}) (?=Join )", text)
    criteria = re.search(r"\bEligibility (Be a current undergraduate student .{30,510}?) "
                         r"(?:\d+ / )?APPLICATION\b", text)
    waiver = PARTNER_WAIVER.search(text)
    forms = [a for a in soup.select("a[href]") if re.fullmatch(
        r"Open the application form[ ↗]*", clean_space(a.get_text(" ")), re.I)]
    if (not calendar or not placement or not mode or not location or not criteria or not waiver
            or placement[1] != waiver[1] or placement[1] not in title or placement[1] not in criteria[1]
            or "partner institutions" not in criteria[1] or "by invitation" not in criteria[1]
            or len(forms) != 1 or not safe_external_url(forms[0]["href"]).startswith("https://")
            or "Complete the application process by" not in clean_space(forms[0].parent.get_text(" "))
            or re.search(r"\b(?:scholarships?|stipends?|charges?|application fee|participation fee|"
                         r"ends? on|end date|session [ab12]|CNY|RMB|USD|GBP|EUR|tuition of|payment required|"
                         r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4})\b|[$€£¥]|(?<!ON )\b20\d\d-\d\d-\d\d", text, re.I)):
        return {}
    # The waiver cannot establish a zero total cost. Keep the explicit exclusions.
    housing = re.search(r"\bThe program(?:me)? does not provide on-campus accommodation\. "
                        r"Participants are expected to arrange [^.]{10,100}\.", text)
    insurance = re.search(r"\binternational students are required to purchase [^.]{10,160}\.", text)
    if ("accommodation" in text.lower() and not housing) or ("insurance" in text.lower() and not insurance):
        return {}
    summary = " ".join(x[0] for x in (placement, housing, insurance) if x)
    topics = " ".join(re.findall(r"Research areas: .{3,175}?(?= [A-Z]{2,6} |\s\d+ / )", text))
    host = placement[1] + " University"
    return dict(calendar, location=location[1], mode_evidence=mode[0], eligibility=criteria[1],
                organizer=host if host in text else placement[1], summary=summary, topic_text=topics or placement[0],
                fee="", fee_eur=None, fee_evidence=waiver[0], funding_available=True, funding_type=["fee waiver"],
                funding_evidence=waiver[0], funding_scope=waiver[0])


_NUMERIC = r"\d{1,2}/\d{1,2}/20\d{2}"


def _mdy(value: str) -> date | None:
    month, day, year = map(int, value.split("/"))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _reu(text: str, title: str, soup: BeautifulSoup) -> dict:
    """Interpret an ambiguous US cutoff only with two corroborating weekdays."""
    if not re.search(r"\bREU Site\b", title, re.I):
        return {}
    period = re.search(rf"\bThe program(?:me)? starts on ({_WEEKDAY}) ({_NUMERIC}) "
                       rf"and ends on ({_WEEKDAY}) ({_NUMERIC})\.", text, re.I)
    call = re.search(rf"\bApplication deadline: ({_NUMERIC})\.", text, re.I)
    if (not period or not call or len(re.findall(_NUMERIC, text)) != 3 or re.search(_NAMED_DATE, text)
            or re.search(r"\b(?:fees?|tuition|unpaid|subject to funding|not guaranteed|tentative)\b", text, re.I)):
        return {}
    start, end, deadline = map(_mdy, [period[2], period[4], call[1]])
    if (not start or not end or not deadline or not deadline < start < end or start.year != end.year
            or max(start.day, end.day) <= 12 or _WEEKDAYS[start.weekday()] != period[1].lower()
            or _WEEKDAYS[end.weekday()] != period[3].lower()):
        return {}
    campus = re.search(r"\b(\d{1,2})-week immersive research experience at ([\w' -]{3,70} (?:University|College)) "
                       r"in ([\w' -]{2,50}, [A-Z]{2}) funded by NSF\b", text)
    project = re.search(r"\bStudents will work on one of the projects (?:(?:listed )?above )?supervised directly by "
                        r"(?:a|an) ([\w' -]{3,70}) faculty member\.", text)
    audience = re.search(r"\bTo be eligible, students must be .{15,250}?undergraduate programs?\.", text)
    award = COHORT_STIPEND.search(text)
    blocks = [node for node in soup.select("p,li") if not node.find(["p", "li"])]
    lines = [clean_space(node.get_text(" ")) for node in blocks]
    portals = [a for a in soup.select("a[href]") if re.fullmatch(
        r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+/?", a["href"])]
    if (not campus or not project or project[1] != campus[2] or not audience or not award or len(portals) != 1
            or set(re.findall(r"\$[\d,]+", text)) != {award[1]} or project[0] not in lines
            or period[0] not in lines or award[0].partition(". ")[0] + "." not in lines
            or re.search(r"\b(?:no|not|never|prior offerings?|previous editions?|if funds permit|"
                         r"depending on|subject to|limited funding)\b", text.replace("at no cost", ""), re.I)
            or any(int(y) != start.year for y in re.findall(r"\b20\d{2}\b", title))
            or award[2] != campus[1] or not 3 <= int(campus[1]) <= 16
            or (end - start).days + 1 not in range(int(campus[1]) * 7 - 2, int(campus[1]) * 7 + 1)):
        return {}
    form = portals[0].find_parent(["li", "p"])
    cutoffs = [node for node, line in zip(blocks, lines) if line.startswith(call[0])]
    if (not form or len(form.select("a[href]")) != 1 or len(cutoffs) != 1 or cutoffs[0].parent is not form.parent
            or not clean_space(form.get_text(" ")).startswith("Apply through NSF ETAP")):
        return {}
    summary = [project[0]]
    if skills := re.search(r"Students will be mentored directly by [^.]{30,260}\.", text):
        summary.insert(0, skills[0])
    if late := re.search(r"Applications after the deadline [^.]{10,130}\.", text):
        summary.append(late[0])
    benefits = ["stipend", "accommodation"]
    evidence = award[0]
    if COHORT_TRAVEL in lines:
        evidence += " … " + COHORT_TRAVEL
        benefits.append("travel grant")
    return dict(start_date=start, end_date=end, duration_evidence=period[0], labelled_period=True,
                deadline=deadline, deadline_evidence=call[0], eligibility=audience[0], organizer=campus[2],
                location=campus[3], mode_evidence=campus[0], application_link=portals[0]["href"],
                funding_available=True, funding_type=benefits, funding_evidence=evidence,
                funding_scope=evidence, summary=" ".join(summary), supervised_project_evidence=project[0])


def checked_calendar(page: Page, soup: BeautifulSoup, text: str) -> dict:
    if (page.source.layer != "1" or page.source.url != page.url or not page.source.programme_key
            or page.stale_if_error or _date_ranges(page.text) or _jsonld_events(page.html)
            or re.search(r"\b(?:closed|withdrawn|cancell?ed|postponed|remote(?:ly)?|hybrid|virtual|online|"
                         r"(?:high|secondary)[- ]school|(?:company|corporate|industry) (?:jobs?|internships?)|"
                         r"semester|flexible dates|provisional|no longer|not accepting|tentative|"
                         r"choose their own dates|subject to change|not (?:offered|available|waived|covered))\b",
                         re.sub(r"\b(?:virtual (?:interview|viewing)|online housing scams)\b", "", text), re.I)):
        return {}
    titles = {clean_space(h.get_text(" ")) for h in soup.select("h1")}
    if len(titles) != 1 or not page.title.startswith(title := titles.pop()):
        return {}
    fields = _lab(text, title, soup) or _reu(text, title, soup)
    if not fields or any(quote not in page.text for key, v in fields.items()
                         if isinstance(v, str) and key not in {"summary", "topic_text", "application_link"}
                         for quote in v.split(" … ")):
        return {}
    return dict(fields, title=title, programme_confirmed=True, registered_cohort=True, mode="in-person")
