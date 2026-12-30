"""Verify mutually linked residential research, admissions and participant instructions."""
from __future__ import annotations

from dataclasses import replace
import re
from urllib.parse import urlsplit

from .date_extraction import _NAMED_DATE, _WEEKDAY, _WEEKDAYS, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import _links, _usable, visible_programme_html
from .evidence import record_origin
from .extract import _applications_closed, _applications_not_open, _deadline_status, _extract_candidate, _region_priority
from .fee_extraction import _fee_to_eur
from .models import Candidate, Page
from .parse import is_excluded_programme
from .stipend_terms import HOUSING, PAY, PAY_MIX, WEEKS
from .topic_taxonomy import classify_topics
from .utils import clean_space


def _campus_calendar(programme: str, call: str, code: str, city: str):
    """One active track. Require independent end points and a repeated student cutoff."""
    schedules = _date_ranges(programme)
    cutoffs = _all_deadlines(call)
    if (len(schedules) != 1 or len(cutoffs) != 1 or _date_ranges(call)
            or _all_deadlines(programme) or programme.count("Program Period") != 1):
        return
    start, end, period = schedules[0]
    due, _ = cutoffs[0]
    year = start.year
    days = (end - start).days + 1
    title = f"{code} {city}"
    track = re.search(rf"\b{year} {re.escape(title)} will offer a program with this schedule "
                      rf"\(only Program ([A-Z])\): Program Period \1 {re.escape(period)} \({days} days\)", programme)
    stamp = f"{_WEEKDAYS[due.weekday()].title()}, {due:%B} {due.day}, {due.year}"
    deadline = re.search(rf"\bThe application deadline is {re.escape(stamp)} at "
                         r"((?:[01]\d|2[0-3]):[0-5]\d) Japan time\b", call)
    if (not track or not deadline or not due < start <= end or end.year != year
            or call.casefold().count("application deadline") != 2 or call.count(stamp) != 2
            or f"Application deadline {stamp} at {deadline[1]} Japan time" not in call
            or f"{due:%B} {due.day}, {deadline[1]} Application submission deadline" not in programme
            or f"Applications for {code} {year} are now open" not in call
            or f"{start:%B} {start.day} Start of {title} {year} {end:%B} {end.day} End of {title} {year}" not in programme):
        return
    return dict(start_date=start, end_date=end, duration_days=days, duration_evidence=track[0],
                deadline=due, deadline_status=_deadline_status(due), deadline_evidence=deadline[0])


def campus_internship(root: Page, application: Page, details: Page, profile: dict) -> Candidate | None:
    """The registered hub identifies the lab programme. Only the linked tuition
    and schedule page can establish awards; a follow-on degree is a separate offer.
    """
    title = re.fullmatch(r"Summer Internship Program in ([A-Z]\w+) \(([A-Z]{3,10}) \1\)｜"
                         r"([^｜]+, The University of [A-Z][\w ]+)", root.title)
    if not title or details.title != "Program｜" + title[3] or application.title != "How to Apply｜" + title[3]:
        return None
    city, code, host = title.groups()
    texts = []
    for p in (root, details, application):
        doc = visible_programme_html(p)
        if len(doc.select("main")) != 1 or _jsonld_events(p.html):
            return None
        body = clean_space(doc.main.get_text(" "))
        if (not body or body not in p.text or _applications_closed(p.text) or _applications_not_open(p.text)
                or re.search(r"\b(?:closed|cancelled|postponed|extended|remote|hybrid|virtual|no longer|"
                             r"online only|not guaranteed|subject to availability|additional fees?)\b", p.text, re.I)):
            return None
        if p is root:
            links = list(_links(p, soup=doc.main))
            if ([url for url, label in links if label == "program"] != [details.url]
                    or [url for url, label in links if label == "how to apply"] != [application.url]):
                return None
        texts.append(body)
    home, programme, call = texts
    calendar = _campus_calendar(programme, call, code, city)
    summary = re.match(rf"{code} {city} provides hands-on research internship [^.]{{1,140}}\..{{1,300}}?"
                       r"a (\w+)-week summer program for [^.]{1,80}undergraduate students\..{1,130}?"
                       r"All participants will be assigned to a laboratory [^.]{1,120}conduct a research project "
                       r"under the guidance of [^.]{1,100}\.", home)
    eligibility = re.search(r"\bParticipants must be in their undergraduate program at an overseas college or university "
                            r".{1,335}?Participants are required to participate in all activities including classes, "
                            rf"laboratory work, and special events organized by {code}\.", programme)
    attendance = re.search(rf"\b{code} {city} participants are to be housed in a designated accommodation by the Program\. "
                           r"They must check in [^.]{1,130}\.", programme)
    price = re.search(r"\bParticipation Fee (JPY [1-9]\d{0,2}(?:,\d{3})+) Note: This fee must be remitted "
                      r"by the designated date\. Please be advised that the fee is non-refundable once paid, "
                      r"regardless of the reason\.", programme)
    award = re.search(rf"\b\w+ provides a {code} scholarship and accommodation to participants\. "
                      rf"{code} scholarship amount JPY [1-9]\d{{0,2}}(?:,\d{{3}})+(?![\d,.])", programme)
    if (not calendar or not summary or not eligibility or not attendance or not price or not award
            or not 0 <= WEEKS.get(summary[1], 0) * 7 - calendar["duration_days"] <= 2
            or f"Apply through the {code} online application system" not in call
            or "will not have completed their bachelor's (equivalent level) degree program" not in eligibility[0]
            or "considering matriculating to graduate level study" not in eligibility[0]
            or "Arrive in Japan and check into the designated accommodation" not in programme
            or f"{city} campus" not in programme or programme.casefold().count("participation fee") != 1
            or programme.casefold().count("scholarship amount") != 1
            # An insurance exclusion is not a withdrawn scholarship or room.
            or re.search(r"\b(?:tuition|fees?|scholarship) (?:of |is )?(?:JPY|\d)|"
                         r"\b(?:accommodation|housing|scholarship|funding)(?: (?:costs?|places?))? "
                         r"(?:(?:is|are|will be) )?not (?:covered|available|provided)|"
                         r"\bno (?:scholarship|funding|accommodation)\b", programme.replace(price[0], "") + " " + call, re.I)
            or is_excluded_programme(programme.replace("bachelor's (equivalent level) degree program", ""))
            or is_excluded_programme(call)):
        return None
    name = root.title.partition("｜")[0]
    topics = classify_topics(name, summary[0], profile.get("preferred_topics", []))
    row = Candidate(
        **calendar, title=name, organizer=host, type="summer_research_programme",
        source_layer=root.source.layer, registry_id=root.source.source_id,
        region_priority=_region_priority(root.source.region, profile), source_url=root.url,
        application_link=application.url, mode="in-person", mode_evidence=attendance[0],
        location=f"{city}, Japan", eligibility=eligibility[0], target_level="undergraduate",
        fee=price[1], fee_eur=_fee_to_eur(price[1], profile), fee_evidence=price[0],
        funding_available=True, funding_type=["scholarship", "accommodation support"],
        funding_evidence=award[0], funding_scope=award[0], summary=summary[0],
        topic_keywords=topics.primary + topics.secondary, primary_topics=topics.primary,
        secondary_topics=topics.secondary, topic_evidence=topics.evidence, recommendation_reason="", risk_points="",
    )
    for field in ("duration", "start_date", "end_date", "eligibility", "mode", "location", "fee", "funding", "funding_scope"):
        record_origin(row, field, details.url)
    for field in ("deadline", "application_link"):
        record_origin(row, field, application.url)
    row.evidence_excerpts["location"] = attendance[0]
    return row


def _documents(root, application, details):
    roles = root.source.evidence_urls
    urls = {root.url, application.url, details.url}
    if (roles != {"application": application.url, "programme": details.url} or len(urls) != 3
            or not root.source.programme_key or root.source.url != root.url or not all(map(_usable, urls))
            or len({urlsplit(url).netloc for url in urls}) != 1):
        return
    bodies = []
    for p in (root, application, details):
        if (p.stale_if_error or p.source.layer != "1" or p.source.programme_key != root.source.programme_key
                or _jsonld_events(p.html)):
            return
        doc = visible_programme_html(p, keep_navigation=True)
        if (len(doc.select("main")) != 1 or len(doc.select("main h1")) != 1
                or not (urls - {p.url}) <= {url for url, _ in _links(p, soup=doc)}):
            return
        text = clean_space(doc.main.get_text(" "))
        if not text or text not in p.text or not p.title.startswith(clean_space(doc.main.h1.get_text(" "))):
            return
        bodies.append(text)
        if p is root:
            portals = [a["href"] for a in doc.main.select("a[href]")
                       if clean_space(a.get_text(" ")).casefold() in {"apply today", "apply now"}]
            domain = urlsplit(root.url).hostname.removeprefix("www.")
            if (not domain.endswith(".edu") or len(portals) != 1 or not _usable(portals[0])
                    or not urlsplit(portals[0]).hostname.endswith("." + domain)):
                return
    return bodies


def _cutoff(home, call, faq, code, year, period):
    notice = re.search(rf"\bThe {code} program application for Summer {year} is now open\. "
                       r"The application deadline is ([A-Za-z.]+ \d{1,2})\.", home)
    due = re.search(r"\bApplications, unofficial transcripts and letters of recommendation are due electronically by "
                    rf"(\d{{1,2}} [ap]\.m\.) \([A-Za-z ]+ Time\) ({_WEEKDAY}), ({_NAMED_DATE})\.", call)
    if (not due or not notice or notice[1] + f", {year}" != due[3]
            or len(re.findall(r"\bapplication deadline\b", home, re.I)) != 1
            or re.search(_NAMED_DATE, home.replace(period, ""))):
        return
    cutoff = _safe_parse_date(due[3])
    if (not cutoff or _WEEKDAYS[cutoff.weekday()] != due[2].lower()
            or "two letters of recommendation on or before " + due[0].split(" by ")[1] not in call
            or f"including letters of recommendation) by {due[1]} on {due[2]}, {due[3]}." not in faq
            or re.findall(_NAMED_DATE, call) != [due[3]] * 2 or re.findall(_NAMED_DATE, faq) != [due[3]] * 2):
        return
    # An expressly different cohort can be closed next to a new admissions notice.
    current = call.replace(f"The application for the {year - 1} cohort is now closed.", "")
    if (set(re.findall(r"\b20\d\d\b", current)) != {str(year)}
            or set(re.findall(r"\b20\d\d\b", re.sub(rf"since mid-[A-Za-z]+ {year - 1}", "", faq))) != {str(year)}
            or re.search(r"\b(?:closed(?!-toe)|cancelled|canceled|withdrawn applications?|postponed|no longer|"
                         r"not (?:accepting|open|guaranteed|available)|if funds permit|deadline extended|"
                         r"remote(?:ly)?|virtual|hybrid|online only|extended|unpaid|fees?|tuition|"
                         r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|20\d\d-\d\d-\d\d)\b", " ".join([home, current, faq]), re.I)):
        return
    return cutoff, due[0]


def linked_intake(root: Page, application: Page, details: Page, profile: dict) -> Candidate | None:
    if not (docs := _documents(root, application, details)):
        return None
    home, call, faq = docs
    name = re.match(r"([A-Z]{2,12}) Program\b", home)
    periods = _date_ranges(home)
    if not name or len(periods) != 1 or _date_ranges(call) or _date_ranges(faq):
        return None
    code = name[1]
    start, end, span = periods[0]
    if (not call.startswith(code + " Admissions ") or not faq.startswith(code + " Program Frequently Asked Questions ")
            or f"the next {code} Program cohort are {span}." not in home or start.year != end.year
            or not (decision := _cutoff(home, call, faq, code, start.year, span)) or decision[0] >= start):
        return None
    title = f"Summer Undergraduate Research Training ({code}) Program"
    intro = re.search(rf"The {re.escape(title)} provides [^.?!]{{20,260}}\.", home)
    projects = re.search(r"\bProjects span [^.?!]{15,230}\.", home)
    schedule = re.search(rf"We require {code} participants to be on site for ([a-z]+) weeks\b", faq)
    host = re.search(r"Designated housing near ([\w -]+ (?:College of Medicine|University)) The ", home)
    lab = re.search(r"You will be matched according to mentor availability, funding, and your research interest\. "
                    r"We will notify you prior to the start of the program regarding your lab assignment\.", faq)
    venue = re.search(r"reside in the Greater ([\w -]{3,35}) area and can reliably commute to the ([^.]{4,70})\.", faq)
    eligibility = re.search(r"All applicants must currently be attending a university in the United States "
                            r"and returning .{40,560}?science fair award\.", faq)
    work = re.search(r"Only international students who are employable [^.]{20,135} are eligible to apply\.", faq)
    pay = PAY.search(faq)
    housing = HOUSING.search(faq)
    if (not intro or "summer research projects for undergraduates" not in intro[0]
            or not all((host, lab, venue, eligibility, work, pay, housing, schedule))
            or f"{pay[0]} {PAY_MIX}" not in faq
            or "minimum GPA" not in eligibility[0] or "graduate before or during" not in eligibility[0]
            or host[1] not in faq or venue[2] not in home or pay[2] != schedule[1]
            or f"compensation package of approximately {pay[1]} for {pay[2]} weeks." not in home
            or "all salary or a combination of salary and allocation for housing or travel" not in home
            or "We only accept students attending college in the U.S." not in call):
        return None
    if not 0 <= 7 * WEEKS.get(pay[2], 0) - (end - start).days - 1 <= 2:
        return None

    row = _extract_candidate(replace(root, text=home), profile, verified_intake=True)
    if (not row or row.source_conflicts or row.fee or row.sessions or row.deadline not in (None, decision[0])
            or (row.start_date, row.end_date) != (start, end)):
        return None
    row.title, row.organizer = title, host[1]
    row.deadline, row.deadline_evidence = decision
    row.deadline_status = _deadline_status(row.deadline)
    row.mode, row.mode_evidence, row.location = "in-person", schedule[0], venue[1]
    row.eligibility, row.target_level = f"{eligibility[0]} … {work[0]}", "undergraduate"
    row.summary = intro[0] + (f" {projects[0]}" if projects else "")
    row.funding_available, row.funding_type = True, ["stipend"]
    row.funding_evidence = row.funding_scope = f"{pay[0]} {PAY_MIX} … {housing[0]}"
    for field in ("mode", "location", "funding", "eligibility", "target_level"):
        record_origin(row, field, details.url)
    for field in ("duration", "start_date", "end_date", "application_link", "summary", "organizer"):
        record_origin(row, field, root.url)
    record_origin(row, "deadline", application.url)
    return row
