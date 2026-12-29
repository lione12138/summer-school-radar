"""Reconcile a campus placement with a registered application guide."""
import re
from urllib.parse import urlsplit

from .date_extraction import _NAMED_DATE, _WEEKDAY, _WEEKDAYS, _jsonld_events, _safe_parse_date
from .edition_links import _links, visible_programme_html
from .evidence import record_origin
from .extract import _deadline_status, _region_priority
from .models import Candidate, Page
from .paired_intake import _AWARD_CONFLICT, _STOP
from .stipend_terms import CAMPUS_PAY
from .topic_taxonomy import classify_topics
from .urls import safe_external_url
from .utils import clean_space


_PERIOD = re.compile(
    rf"The (?P<name>[A-Z]{{2,10}}) program(?:me)? runs for (?P<weeks>\d{{1,2}}) weeks, "
    rf"starting on ({_WEEKDAY}), ({_NAMED_DATE}) and ending on ({_WEEKDAY}), ({_NAMED_DATE})\."
)
_SUBMIT = re.compile(rf"Submit completed application form(?:, including [^,.]{{5,120}},)? by ({_NAMED_DATE})\.")
_LAB = re.compile(r"\bStudents will work on independent research projects in the laboratories of their faculty mentors\.")
_CONFLICT = re.compile(
    r"[$€£]|\b(?:stipends?|compensation|submit completed|apply by|extended|"
    r"deadline (?:is|for|of)|deadline:|(?:application|registration) deadline|"
    r"(?:applications?|portal|registration) (?:will )?(?:close[sd]?|ends?)|"
    r"(?:responsible for|must pay|pay for|at (?:their|your) own expense)|costs?|not (?:included|covered)|"
    rf"(?:due|by|until) {_NAMED_DATE})\b", re.I,
)


def _text(tag):
    return clean_space(tag.get_text(" "))


def _main(page: Page):
    doc = visible_programme_html(page)
    body = doc.select("main")
    if len(body) == 1 and not _jsonld_events(page.html):
        return body[0]
    return None


def _period(first, day, last, end_day, weeks):
    start, end = _safe_parse_date(day), _safe_parse_date(end_day)
    if (not start or not end or start.year != end.year or not 3 <= weeks <= 16
            or _WEEKDAYS[start.weekday()] != first.lower() or _WEEKDAYS[end.weekday()] != last.lower()
            or abs((end - start).days + 1 - 7 * weeks) > 3):
        return None
    return start, end


def _placement(root, application, profile, *, dates, due, **fields):
    start, end = dates
    if not due or not 0 < (start - due).days <= 365:
        return None
    title = f"{root.source.name} {start.year}"
    topics = classify_topics(title, fields["summary"], profile.get("preferred_topics", []))
    row = Candidate(
        title=title, type="summer_research_programme", source_layer=root.source.layer,
        registry_id=root.source.source_id, region_priority=_region_priority(root.source.region, profile),
        source_url=root.url, application_link=application.url, mode="in-person", target_level="undergraduate",
        start_date=start, end_date=end, duration_days=(end - start).days + 1, deadline=due,
        deadline_status=_deadline_status(due), fee="", fee_eur=None, funding_available=True,
        funding_type=["stipend", "travel support"], funding_scope=fields["funding_evidence"],
        topic_keywords=topics.primary + topics.secondary, primary_topics=topics.primary,
        secondary_topics=topics.secondary, topic_evidence=topics.evidence,
        recommendation_reason="", risk_points="", **fields,
    )
    record_origin(row, "application_link", application.url)
    row.evidence_excerpts["location"] = row.mode_evidence
    return row


def fellowship_application(root: Page, application: Page, profile: dict) -> Candidate | None:
    """The student checklist supplies a cutoff. Neither notifications nor references can supply it."""
    home, guide = _main(root), _main(application)
    host = root.title.rpartition(" | ")[2]
    if (not home or not guide or not host or not root.source.name.startswith(host + " ")
            or application.title != "Apply | " + root.title
            or not root.source.name.endswith("Undergraduate Research Fellowship")
            or {u for u, t in _links(root, soup=home) if t.endswith("apply")} != {application.url}):
        return None
    text, instructions = _text(home), _text(guide)
    dates = list(_PERIOD.finditer(text))
    awards = list(CAMPUS_PAY.finditer(text))
    calls = [m for li in guide.select("li") if (m := _SUBMIT.fullmatch(_text(li)))]
    if len(dates) != 1 or len(awards) != 1 or len(calls) != 1:
        return None
    period, award, call = dates[0], awards[0], calls[0]
    name, weeks = period["name"], period["weeks"]
    span = _period(*period.groups()[2:], int(weeks))
    if not span or name != award["name"] or weeks != award["weeks"]:
        return None
    year = span[0].year
    campus = re.search(rf"The {name} program(?:me)? is located on ({award['campus']}[’']s [\w -]{{1,45}} Campus)\b", text)
    project = _LAB.search(text)
    if (not campus or not project or f"Program Dates {period[0]}" not in text
            or f"Undergraduate Research Fellowship ({name})" not in text
            or f"The {year} Application Cycle is OPEN!" not in text
            or not instructions.startswith(f"{year} {name} Application ")
            or not period.end() < project.start() < award.start()):
        return None
    groups = [_text(ul) for ul in guide.select("ul,ol") if f"full {weeks} weeks" in _text(ul)]
    forms = [a["href"] for a in guide.select("a[href]:not([disabled]):not([aria-disabled=true])")
             if _text(a).lower() == "application form"]
    if (len(groups) != 1 or "Eligibility Requirements" not in instructions
            or "Permanent Residents" not in groups[0] or "GPA" not in groups[0]
            or len(forms) != 1 or not safe_external_url(forms[0]) or urlsplit(forms[0]).scheme != "https"):
        return None
    # The letters are submitted separately. Only accept the simple case in
    # which the effective date agrees and no other participant charge occurs.
    rest = text.replace(award[0], "", 1) + " " + instructions.replace(call[0], "", 1)
    rest = re.sub(rf"Request that your letters of references are e-mailed to \S+ by {re.escape(call[1])}\.", "", rest)
    rest = re.sub(rf"hear by email by {_NAMED_DATE}", "", rest)
    if (_STOP.search(rest) or _AWARD_CONFLICT.search(rest) or _CONFLICT.search(rest)
            or set(re.findall(r"\b20\d\d\b", instructions)) != {str(year)}):
        return None
    # Retain the activities and subject only within the project paragraph.
    # The following payment and former participants' stories are separate.
    summary = project[0]
    for tag in home.select("p"):
        paragraph = _text(tag)
        if project[0] in paragraph and award[0] in paragraph:
            before_pay = paragraph.partition(award[0])[0].strip()
            opening = before_pay.find(f"{name} program is for undergraduate students")
            excerpt = before_pay[max(opening, 0):]
            if project[0] in excerpt and excerpt.endswith(".") and len(excerpt) <= 750 and excerpt in root.text:
                summary = excerpt
    row = _placement(root, application, profile, dates=span, due=_safe_parse_date(call[1]),
                     organizer=host, location=campus[1], mode_evidence=campus[0],
                     eligibility=groups[0], summary=summary, duration_evidence=period[0],
                     funding_evidence=award[0], deadline_evidence=call[0])
    if row:
        for field in ("deadline", "eligibility"):
            record_origin(row, field, application.url)
    return row
