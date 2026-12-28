"""Recover a registered, mentored summer intake with a corroborating application page."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re
from urllib.parse import urlsplit

from .date_extraction import (
    _MONTH_NAME, _NAMED_DATE, _WEEKDAY, _WEEKDAYS, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date,
)
from .edition_links import _links, _usable, visible_programme_html
from .evidence import record_origin
from .extract import _deadline_status, _region_priority
from .fee_extraction import SUPPORTED_FEE_CURRENCIES, _PRICE
from .models import Candidate, Page, ProgrammeSession
from .parse import is_excluded_programme
from .run_date import current_date
from .stipend_terms import WEEKS
from .topic_taxonomy import classify_topics
from .utils import clean_space


@dataclass(frozen=True)
class _Intake:
    opening: date
    deadline: date
    window: str
    periods: list[ProgrammeSession]
    schedule: str
    summary: str
    eligibility: str
    location: str
    attendance: str
    support: str
    support_url: str
    participant_costs: str = ""


# Only a period explicitly attached to the application system. Contact-office
# closures, presentation dates and notification windows are separate events.
_WINDOW = re.compile(
    rf"\b(?:online )?application system (?:will open|opens) on ({_NAMED_DATE}) and "
    rf"(?:will close|closes) at noon on ({_NAMED_DATE}) \([A-Za-z ,]+\)", re.I,
)
_CLOCK = r"(?:0?[1-9]|1[0-2]):[0-5]\d (?:a\.?m\.?|p\.?m\.?) \([A-Z]{2,5}\)"
_TIMED = re.compile(
    rf"\bApplication Period:? ({_WEEKDAY}), ({_NAMED_DATE}), {_CLOCK}\s*[-–—]\s*"
    rf"({_WEEKDAY}), ({_NAMED_DATE}), {_CLOCK}", re.I,
)
_PLAN = re.compile(
    rf"\b(Plan [A-Z]: [\w -]{{2,36}} Course) \(([^)]{{2,35}})\) "
    rf"(({_MONTH_NAME} \d{{1,2}}) \(([A-Za-z]{{3}})\) [–—-] "
    rf"({_MONTH_NAME} \d{{1,2}}) \(([A-Za-z]{{3}})\), (20\d{{2}}))"
)
_STOP = re.compile(
    r"\b(?:cancelled|canceled|postponed|withdrawn|closed|not (?:yet )?open|extended|"
    r"no longer (?:accept\w*|available|open)|not accepting|no (?:further |more )?applications?|"
    r"(?:applications?|registration) (?:has |have |are |is )?(?:now )?(?:ended|full|suspended|not accepted)|"
    r"(?:seats|places|positions|slots|spots) (?:are |have been )?(?:now )?(?:filled|taken)|sold out|fully booked|"
    r"remote(?:ly)?|hybrid|virtual(?:ly)?|online[- ](?:only|participation|course|attendance|option)|"
    r"(?:fully|entirely|delivered|held|offered|participate|attend) online|"
    r"deadline changed|provisional|tentative|subject to change|tuition|(?<!accommodation )fees?|"
    r"(?:course|program(?:me)?|registration|participation) (?:costs?|charges?|price))\b", re.I,
)
_AWARD_CONFLICT = re.compile(
    r"\b(?:(?:no|not (?:offer|provide|cover|reimburse))\b[^.!?]{0,60}\b"
    r"(?:funding|support|assistance|grants?|scholarships?|reimbursements?|airfare|accommodation|travel)|"
    r"(?:funding|support|assistance|grants?|scholarships?|expenses|airfare)\b[^.!?]{0,32}\b"
    r"(?:unavailable|suspended|discontinued|not (?:be )?(?:offered|provided|available|covered|granted))|"
    r"(?:plan|option) [A-Z](?: (?:applicants?|participants?|students?|interns?))? only|"
    r"(?:only|limited to|restricted to|reserved for|exclusive(?:ly)? to) (?:for )?"
    r"(?:(?:applicants|participants|students) (?:in|for|on) )?(?:plan|option) [A-Z])\b", re.I,
)
_AMOUNT = re.compile(
    rf"{_PRICE}|\d+(?:[.,]\d+)*\s?(?:{'|'.join(sorted(SUPPORTED_FEE_CURRENCIES))}\b|€|\$|£|¥)|¥\s?\d+", re.I,
)
_COUNTS = {"one": 1, "two": 2, **WEEKS}


def _duration(label: str) -> tuple[int, str] | None:
    match = re.fullmatch(r"([a-z]+|[1-9]\d?) (day|week|month)s?", label)
    if match:
        count = int(match[1]) if match[1].isdigit() else _COUNTS.get(match[1])
        if count:
            return count, match[2]
    return None


def _consistent_duration(home: str, call: str, days: int) -> bool:
    duration = _duration(home)
    if not duration or duration != _duration(call):
        return False
    count, unit = duration
    if unit == "month":
        return 28 * count <= days <= 31 * count
    if unit == "week":
        return 0 <= count * 7 - days <= 2
    return count == days


def _single(pattern: str, text: str) -> str:
    matches = list(re.finditer(pattern, text))
    return matches[0][0] if len(matches) == 1 else ""


def _residential(home: str, call: str, title: str, root: Page, organizer: str) -> _Intake | None:
    """A separately dated registration guide repeats the full call and the stay."""
    code = re.fullmatch(r"Summer (?:Research )?Internship\s*\(([A-Z][A-Z0-9-]{2,25})\)", title)
    notices = [list(_WINDOW.finditer(t)) for t in (home, call)]
    ranges = _date_ranges(home)
    if (not code or not all(len(n) == 1 for n in notices) or len(ranges) != 1 or _date_ranges(call)
            or notices[0][0].groups() != notices[1][0].groups() or not home.startswith(title)
            or not re.search(rf"\bOnline Registration for {re.escape(code[1])} Application\b", call)):
        return
    notice = notices[1][0]
    opening, deadline = map(_safe_parse_date, notice.groups())
    start, end, span = ranges[0]
    if (not opening or not deadline or deadline.year != start.year or start >= end
            or f"Internship Period {span}" not in home or f"{code[1]}{start.year}" not in home
            or set(re.findall(rf"{_NAMED_DATE} to noon on {_NAMED_DATE}", call, re.I))
            != {f"{notice[1]} to noon on {notice[2]}"}
            or re.findall(rf"{_MONTH_NAME} \d+ to {_MONTH_NAME} \d+: Internship\b", call)
            != [f"{start:%B} {start.day} to {end:%B} {end.day}: Internship"]):
        return
    summary = _single(rf"{re.escape(organizer)} [^.?!]{{0,120}}offers a research internship program(?:me)? "
                      r"for [^.]{12,240}\. Interns will conduct [^.]{4,100} under the mentorship of [^.]{4,95}\.", home)
    audience = _single(r"Applicants must [^?]{12,620}? are not considered\.", home)
    stay = _single(r"Selected interns will stay at the [\w -]{2,55} Guest House, "
                   r"carry out a research project under the mentorship of [^.]{6,170}\.", call)
    # Lodging establishes residential participation, not the teaching venue.
    host = re.match(rf"{re.escape(organizer)} \(([A-Z-]{{2,15}})\)", summary)
    # Keep the limit in the sponsor's quote and the full participant share in
    # a separate excerpt. An accommodation charge is not programme tuition.
    award = _single(rf"The {re.escape(code[1])}{start.year} is not a fully-funded program\. "
                    r"The costs will be shared .{10,120}?Costs supported by [\w -]+ The round-trip airfare "
                    r".{10,150}?up to [\d,]+ [A-Z]{3}\) Travel insurance", home)
    costs = _single(r"Costs covered by the participants .{20,310}?Living and miscellaneous expenses", home)
    cap = re.search(r"up to ([1-9]\d*(?:,\d{3})* [A-Z]{3})", award)
    if not (host and f" at {host[1]}." in summary and audience and stay and cap and "Accommodation fee" in costs
            and f"Costs supported by {host[1]} The round-trip airfare" in award
            and f"exceeding {cap[1]}" in costs and f"{award} {costs}" in home
            and re.search(r"\b(?:undergraduate|postgraduate) students\b", summary)):
        return
    return _Intake(opening, deadline, notice[0], [ProgrammeSession("Internship", start, end, deadline)],
                   span, summary, audience, organizer, stay, award, root.url, costs)


def _plans(home: str, call: str, title: str, application: Page) -> _Intake | None:
    """Match options by name *and* dates. Never turn an application window into a course."""
    periods = list(_TIMED.finditer(call))
    if (len(periods) != 1 or not re.fullmatch(r"[\w -]+ Summer Program(?:me)? 20\d\d", title)
            or _date_ranges(home) or _date_ranges(call) or _TIMED.search(home)):
        return
    notice = periods[0]
    opening, deadline = map(_safe_parse_date, (notice[2], notice[4]))
    if (not opening or not deadline or _WEEKDAYS[opening.weekday()] != notice[1].lower()
            or _WEEKDAYS[deadline.weekday()] != notice[3].lower() or not all(title in t for t in (home, call))
            or "applies to both Plan A and Plan B" not in call or "either or both" not in home):
        return
    plans = list(_PLAN.finditer(home))
    other = list(_PLAN.finditer(call))
    if (len(plans) != 2 or len(other) != 2
            or any(set(re.findall(r"\bPlan ([A-Z])\b", t)) != {"A", "B"} for t in (home, call))
            or [p[1] for p in plans] != ["Plan A: Internship Course", "Plan B: Lecture Course"]):
        return
    sessions = []
    for a, b in zip(plans, other):
        start, end = (_safe_parse_date(f"{a[i]}, {a[8]}") for i in (4, 6))
        if (a[1] != b[1] or a[3] != b[3] or not b[2].endswith("/ On-site") or not title.endswith(a[8])
                or not start or not end or start > end or start <= deadline
                or not _consistent_duration(a[2], b[2].removesuffix(" / On-site"), (end - start).days + 1)
                or _WEEKDAYS[start.weekday()][:3] != a[5].lower() or _WEEKDAYS[end.weekday()][:3] != a[7].lower()):
            return
        sessions.append(ProgrammeSession(a[1], start, end, deadline))
    summary = _single(r"Applicants may apply for either or both .{15,165}?laboratory internship "
                      r"\(Plan A\).{1,130}?lecture course \(Plan B\)\.", home)
    audience = _single(r"Applicants must be beyond high school level\..{15,650}?"
                       r"through the end of the Summer Program\.", home)
    attendance = _single(r"Full on-site participation for the entire program period is required\.", call)
    venues = re.findall(r"The program will be held at ([\w -]+ Campus), ([\w ,’-]+)\.", call)
    if (len(venues) != 1 or any(t.count("Campus,") != 1 for t in (home, call))
            or len(re.findall(r"\bheld (?:at|in)\b", call, re.I)) != 1):
        return
    campus, locality = venues[0]
    # The overview may insert a building and street before the city and country.
    if not re.search(rf"\b{re.escape(campus)}, (?:[^.?!]{{1,90}}, )?{re.escape(locality)}\b", home):
        return
    support = _single(r"Financial support for travel and accommodation may be considered for [^.]{5,140}\. "
                      r"Applicants who wish to request financial support [^.]{8,118}\.", call)
    if not (summary and audience and attendance and support
            and re.search(r"interns will work in [^.]{3,50} laboratory [^.]{10,180}research activities", home)):
        return
    return _Intake(opening, deadline, notice[0], sessions, home[plans[0].start():plans[-1].end()],
                   summary, audience, f"{campus}, {locality}", attendance, support, application.url)


def paired_intake(root: Page, application: Page, profile: dict) -> Candidate | None:
    registry = root.source
    if (not registry.health_id or registry.follow_links or root.url != registry.url
            or registry.evidence_urls != {"application": application.url}
            or application.url == root.url or not registry.programme_key
            or not all(_usable(p.url) for p in (root, application))
            or urlsplit(root.url).netloc != urlsplit(application.url).netloc):
        return None

    bodies = []
    for p in (root, application):
        if (p.stale_if_error or p.source.layer != "1" or p.source.programme_key != registry.programme_key
                or _jsonld_events(p.html)):
            return None
        soup = visible_programme_html(p, keep_navigation=True)
        if len(soup.select("main")) != 1:
            return None
        text = clean_space(soup.main.get_text(" "))
        # Alerts can sit outside main. A dated office holiday is not an admissions closure.
        scoped = re.sub(r"\b(?:office|desk) will be closed (?:for the New Year holidays )?from [A-Z][a-z]+ \d+, 20\d\d",
                        "office holiday", p.text)
        if _STOP.search(scoped) or _AWARD_CONFLICT.search(scoped) or _all_deadlines(scoped):
            return None
        text = text.partition(" FAQ ")[0]
        if not text or text not in p.text or is_excluded_programme(text):
            return None
        bodies.append(text)
    home, call = bodies
    title, _, credit = root.title.partition(" | ")
    organizer = credit.partition("::")[0]
    if not organizer or organizer not in home or organizer not in application.title:
        return None
    terms = _residential(home, call, title, root, organizer) or _plans(home, call, title, application)
    if not terms:
        return None
    # An extra price could represent mandatory tuition. Only the two verified
    # cost-sharing excerpts are accounted for, never a separate price list.
    outside = root.text
    if terms.participant_costs:
        outside = outside.replace(f"{terms.support} {terms.participant_costs}", "", 1)
    if _AMOUNT.search(outside) or _AMOUNT.search(application.text):
        return None
    start = min(s.start_date for s in terms.periods)
    end = max(s.end_date for s in terms.periods)
    if (not terms.opening < terms.deadline < start or end.year != start.year
            or terms.opening.year < start.year - 1 or (end - start).days > 100
            or any(y != str(start.year) for p in (root, application)
                   for y in re.findall(r"20\d\d", p.title + " " + p.url))):
        return None
    sessions = terms.periods if len(terms.periods) > 1 else []
    targets = {url for url, label in _links(root) if re.search(r"\b(?:application|apply)\b", label)}
    # Some universities link a nested alias for a canonical sibling guide.
    # Only accept that alias after matching the named internship and both periods.
    prefix, _, slug = root.url.rstrip("/").rpartition("/")
    guide = application.url.removeprefix(prefix + "/")
    if application.url not in targets and (
        sessions or f"({slug.upper()})" not in title or "/" in guide.strip("/")
        or f"{root.url.rstrip('/')}/{guide}" not in targets
    ):
        return None
    status = "not_open" if current_date() < terms.opening else _deadline_status(terms.deadline)
    topics = classify_topics(title, home, profile.get("preferred_topics", []))
    row = Candidate(
        title=title, organizer=organizer, type="summer_research_programme",
        source_layer=registry.layer, registry_id=registry.source_id, region_priority=_region_priority(registry.region, profile),
        source_url=root.url, application_link=application.url, mode="in-person", mode_evidence=terms.attendance,
        location=terms.location, eligibility=terms.eligibility, target_level="uncertain", summary=terms.summary,
        start_date=start, end_date=end, duration_days=max(p.duration_days for p in terms.periods),
        sessions=sessions, duration_evidence=terms.schedule, deadline=terms.deadline,
        deadline_evidence=terms.window, application_opens=terms.opening, opening_evidence=terms.window,
        deadline_status=status, fee="", fee_eur=None, funding_available=True, funding_evidence=terms.support,
        funding_scope=terms.participant_costs or terms.support,
        funding_type=["financial support" if sessions else "travel grant"],
        topic_keywords=topics.primary + topics.secondary, primary_topics=topics.primary,
        secondary_topics=topics.secondary, topic_evidence=topics.evidence, recommendation_reason="", risk_points="",
        extraction_confidence=1.0,
    )
    for field in ("duration", "start_date", "end_date", "summary", "organizer", "eligibility", "sessions"):
        record_origin(row, field, root.url)
    for field in ("mode", "application_link", "application_opens", "opening_evidence", "deadline"):
        record_origin(row, field, application.url)
    record_origin(row, "location", application.url if sessions else root.url)
    row.evidence_excerpts["location"] = terms.location if sessions else terms.summary
    record_origin(row, "funding", terms.support_url)
    if terms.participant_costs:
        row.evidence_excerpts["funding_scope"] = terms.participant_costs
    return row
