"""Read supervised campus calls with explicit, same-edition student instructions."""
from __future__ import annotations

from dataclasses import replace
from datetime import date
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _all_deadlines, _date_ranges, _MONTH_NAME, _NAMED_DATE, _safe_parse_date
from .models import Page
from .parse import is_excluded_programme
from .research_intake import _application, _EXCLUDED
from .utils import clean_space


_TASK = re.compile(
    r"\b(?:Through hands-on research and faculty mentorship, students [^.]{15,180}|"
    r"undergraduate students work closely with a faculty mentor and their research group on an individual project|"
    r"undergraduate students the opportunity to work closely with [A-Z]+ faculty mentors on solving [^.]{15,200}|"
    r"Working with the [\w -]+ Lab, the participant will develop an independent project [^.]{5,120}|"
    r"you will be matched with a faculty mentor whose research [^.]{15,100}|"
    r"Work alongside scientists applying [^.]{30,180})\."
)
_STOP = re.compile(
    r"\b(?:not (?:yet )?(?:live|open)|no longer available|sold out|waitlist|closed|priority deadline|"
    r"extension of the deadline|extended|withdrawn|subject to (?:change|approval|funding)|"
    r"fees?|tuition|partial support|unpaid|self[- ]funded|previous year|payment|"
    r"currently unavailable|applications?[^.!?]{0,52}(?:ended|on hold|paused|suspended)|"
    r"only (?:some|selected|eligible|a few)|only [^.!?]{0,58}\b(?:grants?|funding|support|stipends?)|"
    r"(?:stipends?|housing|funding|support) "
    r"(?:is |are |will be )?(?:not|conditional|competitive|limited|restricted|available only)|"
    r"must be paid|(?:students|participants|interns) (?:will |do )?not receive|"
    r"(?:previous|former|past|last year.?s) (?:students|participants|interns)|"
    r"optional attendance|(?:fully|partly|conducted|held|participate) online|"
    r"fully booked|remote(?:ly)?|virtual(?:ly)?|hybrid|cancell?ed|postponed|"
    r"no longer (?:accepted|accepting)|(?:applications?|registration) (?:has |have |are |is )?(?:now )?"
    r"(?:ended|suspended|on hold)|(?:places|seats|slots|positions) (?:have been |are )?(?:filled|taken))\b", re.I,
)
_YEAR_FIRST = re.compile(
    rf"\bThe (20\d\d) summer program will run from ({_MONTH_NAME} \d{{1,2}}) [–-] "
    rf"({_MONTH_NAME} \d{{1,2}})(?=\s*\. The application deadline)", re.I,
)
_DOUBLE_WINDOW = re.compile(
    rf"\bApplication deadline: Application will be open on ({_NAMED_DATE}) and due on ({_NAMED_DATE})\.", re.I,
)
_AWARD = re.compile(
    r"\b(?:Selected participants receive: A summer research stipend of \$[\d,]+\. "
    r"On-campus housing for the duration of the program\. Meal support\. Travel assistance of up to \$[\d,]+\.|"
    r"Students receive a stipend of \$[\d,]+ for the summer\. Additionally, students receive free housing, "
    r"travel to/from the REU site, and other benefits\.|"
    r"(?:Stipends, Lodging, and Travel Expenses: )?Participants will receive a \$[\d,]+ stipend and University housing is provided\. "
    r"Travel costs to and from ([A-Z][\w -]{2,60}) are also covered\."
    r"(?: \$[\d,]+ for post-REU conference travel is also available to every participating student\.)?|"
    r"Participants receive: A \$[\d,]+ stipend Lodging and meals Reimbursement for travel to and from "
    r"([\w -]+ University)(?= After being accepted)|"
    r"Interns will be given a stipend for the summer\. Housing and travel expenses will be covered\.)"
)
_AUDIENCE = re.compile(
    r"\b(?:Eligibility: (Must be U\.S\. Citizen or Permanent Resident,.{50,800}?Applicants cannot be "
    r"currently enrolled at [^.]+\.)|"
    r"Eligibility Requirements: (Applications for the REU program are sought from .{50,500}?"
    r"as of the start of the REU program\.)|"
    r"Who Should Apply\? (Four-year college and university students: .{60,1200}?"
    r"Must be a U\.S\. Citizen or Permanent Resident\. Prior research experience is not required\.)|"
    r"(This program is open only to students currently enrolled in U\.S\. colleges and universities\.)|"
    r"(This \d+-week summer research experience offers a [^.]{3,100} community college student [^.]{3,150}\.))"
)


def _calendar(text: str, domain: str) -> dict:
    """Separate an application period from a project and never infer a year from today's date."""
    ranges = _date_ranges(text)
    short = list(_YEAR_FIRST.finditer(text))
    duplicate = list(_DOUBLE_WINDOW.finditer(text))
    if len(duplicate) == 1 and len(ranges) == 2:
        opens, due, window = ranges.pop(0)
        proof = duplicate[0]
        if (f"submit your application between {window}" not in text
                or tuple(map(_safe_parse_date, proof.groups())) != (opens, due)
                or not opens < due or _all_deadlines(text.replace(proof[0], ""))):
            return {}
        fields = dict(deadline=due, deadline_evidence=proof[0], application_opens=opens, opening_evidence=window)
    elif duplicate:
        return {}
    else:
        fields = {}
    if len(short) == 1 and not ranges:
        year, first, last = short[0].groups()
        start, end = (_safe_parse_date(f"{d}, {year}") for d in (first, last))
        span = short[0][0]
    elif len(ranges) == 1 and not short:
        start, end, span = ranges[0]
        if not span.startswith("Program Start Date:") and not re.search(
            r"\b(?:program dates:|(?:internship|program) (?:runs|will run) from) $", text.partition(span)[0], re.I,
        ):
            return {}
    else:
        return {}
    if not start or not end or start.year != end.year or not 21 <= (end - start).days + 1 <= 112:
        return {}
    if not fields:
        email = re.search(rf"\bEmail your application to [\w.+-]+@([\w.-]+) by ({_NAMED_DATE})\.", text)
        if email and email[1] == domain and not _all_deadlines(text):
            fields = dict(deadline=_safe_parse_date(email[2]), deadline_evidence=email[0])
        elif not (fields := _application(text, start)):
            return {}
        openings = list(re.finditer(rf"\bApplication (?:portal )?opens:?(?: on)? ({_NAMED_DATE})", text, re.I))
        if len(openings) > 1:
            return {}
        if openings:
            fields.update(application_opens=_safe_parse_date(openings[0][1]), opening_evidence=openings[0][0])
    deadline, opening = fields.get("deadline"), fields.get("application_opens", date.min)
    if not deadline or not 0 < (start - deadline).days <= 365 or not opening or opening >= deadline:
        return {}
    labelled = re.findall(rf"\bApplications for Summer (20\d\d) open ({_NAMED_DATE})", text)
    if any(int(year) != start.year or _safe_parse_date(day) != opening for year, day in labelled):
        return {}
    return dict(fields, start_date=start, end_date=end, duration_evidence=span, labelled_period=True)


def _residential(body, text: str, year: int, award: re.Match, fields: dict) -> dict:
    """A host label, course period or programme location must agree with the benefit."""
    venue = re.search(r"Host Institution: (University of [\w -]+), ([\w -]+, [\w -]+) Program Dates:", text)
    if venue and f"Spend Summer {year} at the {venue[1]} working alongside faculty" in text:
        sponsor = re.search(r"\(REU\) offered through ([^.]{3,95})\.", text)
        if sponsor:
            return dict(organizer=sponsor[1], location=f"{venue[1]}, {venue[2]}", mode_evidence=venue[0])
    if campus := re.search(r"\bLocation: (University of [\w -]+), ([\w -]+, [A-Z]{2}) Application deadline:", text):
        return dict(organizer=campus[1], location=f"{campus[1]}, {campus[2]}", mode_evidence=campus[0])
    if re.search(r"\b(?:Location|Host Institution):", text, re.I):
        return {}
    if award[1]:
        if host := re.search(r"at the (University of [\w -]+) offers a research experience program", text):
            return dict(organizer=host[1], location=award[1], mode_evidence=award[0])
    if award[2]:
        marker = f"The {year} program will run from {fields['duration_evidence']} at {award[2]} in "
        if site := re.search(re.escape(marker) + r"([\w -]+, [\w -]+)\.", text):
            return dict(organizer=award[2], location=site[1], mode_evidence=site[0])
    # A recap of last year's in-person workshop cannot prove attendance.
    # Require the programme's location beside this year's dated application block.
    labels = body.select('[aria-label="Program location"]')
    if len(labels) != 1:
        return {}
    label = labels[0]
    sections = label.parent.find_all("section", recursive=False)
    parts = list(label.stripped_strings)
    place, host = parts if len(parts) == 2 else ("", "")
    if len(sections) != 1 or not re.fullmatch(r"[\w -]+, [\w -]+", place) or not host:
        return {}
    call = clean_space(sections[0].get_text(" "))
    if (not call.startswith(f"{year} Summer Program applications ") or not award[0].startswith("Interns will be given")
            or not all(q in call for q in (fields["deadline_evidence"], fields["duration_evidence"], award[0]))
            or f"together with scientists at the {host} to" not in text
            or [q["datetime"] for q in sections[0].select("time[datetime]")]
            != [fields[k].isoformat() for k in ("deadline", "start_date", "end_date")]):
        return {}
    return dict(organizer=host, location=place, mode_evidence=clean_space(label.get_text(" ")))


def _portal(body, page: Page, domain: str, fields: dict) -> str:
    # An email call may also have unrelated university admission buttons.
    if fields["deadline_evidence"].startswith("Email your application to "):
        contact = fields["deadline_evidence"].split(" to ", 1)[1].split(" by ", 1)[0]
        return page.url if body.find("a", href=f"mailto:{contact}") else ""
    targets = {a["href"] for a in body.select("a[href]")
               if re.match(r"Apply (?:now|here|on)\b", clean_space(a.get_text(" ")), re.I)}
    if len(targets) != 1:
        return ""
    url = targets.pop()
    if re.fullmatch(r"https://(?:etap\.nsf\.gov/award/\d+/opportunity/\d+|academicjobsonline\.org/ajo/jobs/\d+)", url):
        return url
    if re.fullmatch(rf"https://(?:[a-z0-9-]+\.)*{re.escape(domain)}/[\w./~-]*(?:\?id=\d+)?", url):
        return url
    return ""


def university_call(page: Page, soup: BeautifulSoup) -> tuple[Page, dict] | None:
    """The caller has already checked single-source registration and freshness."""
    domain = ".".join((urlsplit(page.url).hostname or "").split(".")[-2:])
    roots = soup.select("main") or soup.select("article")
    if len(roots) != 1 or not domain.endswith(".edu") or _STOP.search(page.text):
        return None
    body = roots[0]
    text = clean_space(body.get_text(" "))
    # Distinguish outreach and networking audiences from eligible applicants.
    scope = text.replace("peers, and industry professionals.", "peers.")
    scope = scope.replace("help lead hands-on activities for high school students,", "help lead hands-on activities,")
    if (_EXCLUDED.search(scope) or is_excluded_programme(text) or re.search(r"\bscholarships?\b", text, re.I)
            or re.search(r"\bonline\b", scope.replace("apply online", ""), re.I)
            or not (task := _TASK.search(text))
            or re.search(r"\b(?:no|not|never|previously|optional|may)\b[^.]{0,42}$", text[:task.start()], re.I)):
        return None
    visible = clean_space(soup.get_text(" "))
    fields = _calendar(text, domain)
    if not fields or _calendar(visible, domain) != fields or not (portal := _portal(body, page, domain, fields)):
        return None
    year = fields["start_date"].year
    if any(int(y) != year for y in re.findall(r"\b20\d\d\b", page.title + " " + page.url)):
        return None
    awards = list(_AWARD.finditer(text))
    audience = list(_AUDIENCE.finditer(text))
    if (len(audience) > 1 or len(awards) > 1
            or len(re.findall(r"\b(?:Location|Host Institution):", text, re.I)) + len(body.select('[aria-label="Program location"]')) > 1):
        return None
    if audience:
        fields["eligibility"] = audience[0][audience[0].lastindex]
    if not awards:
        if (not audience or not audience[0][5] or not re.search(r"\bREU\b", page.title)
                or not fields["duration_evidence"].startswith("Program Start Date:")
                or not task[0].startswith("Working with the ")):
            return None
        fields.update(attendance_unconfirmed=True)
        if host := re.search(r"\bLab at ([\w -]+ University) investigates\b", text):
            fields["organizer"] = host[1]
    else:
        award = awards[0]
        rest = page.text.replace(award[0], "", 1)
        if (re.search(r"[$€£]|\b(?:USD|dollars|stipend|(?:no|without|conditional|competitive) (?:housing|grant|funding|support)|"
                      r"must (?:pay|cover)|grants? (?:are|is)|funding|at (?:your|their) own expense)\b", rest, re.I)
                or re.search(r"\b(?:no|not|only|some|previously|formerly|prior|last year|20\d\d)\b[^.]{0,30}$",
                             text[:award.start()], re.I)
                or re.match(r"\s*(?:if|when|subject to|only|depending on|unless)\b", text[award.end():], re.I)):
            return None
        place = _residential(body, text, year, award, fields)
        if not place or (not audience and not body.select_one('[aria-label="Program location"]')):
            return None
        fields.update(place, mode="in-person", funding_available=True, funding_evidence=award[0],
                      funding_type=["stipend"], funding_scope=award[0])
    if fields.get("organizer") and fields["organizer"] not in page.text:
        return None
    for para in body.select("p"):
        quote = clean_space(para.get_text(" "))
        if ((task[0] in quote or "together with scientists at the " in quote)
                and quote in page.text and 90 <= len(quote) <= 550):
            fields["summary"] = quote
            break
    if any(value not in page.text for k, value in fields.items() if k.endswith("_evidence") or k == "eligibility"):
        return None
    title = page.title.partition(" | ")[0]
    if not (re.fullmatch(r"[A-Z][\w -]+ REU: [\w -]+", title) and title.partition(":")[0] in text):
        title = page.source.name
    fields.update(title=title, application_link=portal, programme_confirmed=True, registered_cohort=True,
                  supervised_project_evidence=task[0])
    return replace(page, text=text), fields
