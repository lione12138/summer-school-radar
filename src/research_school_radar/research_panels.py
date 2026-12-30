"""Isolate a registered summer call from unrelated academic-year openings."""
from __future__ import annotations

from dataclasses import replace
import re

from .date_extraction import _WEEKDAYS, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import visible_programme_html
from .models import Page
from .stipend_terms import WEEKS
from .utils import clean_space


def _text(node):
    return clean_space(node.get_text(" "))


def _calendar(text, lines):
    periods = _date_ranges(text)
    cutoffs = _all_deadlines(text)
    if len(periods) != 1 or len(cutoffs) != 1:
        return
    start, end, period = periods[0]
    due, label = cutoffs[0]
    entries = {}
    for key in ("Application Opens", "Application Deadline"):
        found = [s for s in lines if s.startswith(key + ":")]
        if len(found) != 1:
            return
        value = found[0].split(": ", 1)[-1].partition(" at ")[0]
        parsed = _safe_parse_date(value)
        if not parsed or not value.lower().startswith(_WEEKDAYS[parsed.weekday()] + ", "):
            return
        entries[key] = parsed, found[0]
    opening, opened = entries["Application Opens"]
    deadline, closing = entries["Application Deadline"]
    if (due == deadline and opening < deadline < start <= end and label.startswith("Application Closes:")
            and lines.count("Program Dates: " + period) == 1):
        return dict(application_opens=opening, opening_evidence=opened, deadline=deadline,
                    deadline_evidence=closing, start_date=start, end_date=end, duration_evidence=period)


def summer_panel(page: Page) -> tuple[Page, dict] | None:
    """Require reciprocal ARIA ownership. Do not absorb a neighbour's date, grant or portal."""
    doc = visible_programme_html(page)
    buttons = doc.select('[role="button"][aria-controls]')
    summer = [b for b in buttons if "Summer Research Program" in _text(b)]
    if (len(summer) != 1 or not summer[0].get("id") or _jsonld_events(page.html)
            or _text(summer[0]) != "Summer Research Program [Application Open]"):
        return None
    button = summer[0]
    panels = doc.find_all(id=button["aria-controls"])
    if (len(panels) != 1 or panels[0].get("role") != "region"
            or panels[0].get("aria-labelledby") != button["id"] or panels[0].parent is not button.parent
            or len(doc.find_all(id=button["id"])) != 1
            or len(doc.find_all(attrs={"aria-controls": button["aria-controls"]})) != 1):
        return None
    panel = panels[0]
    text = _text(button.parent)
    # Leave global alerts in scope. Only sibling calls with separate controls
    # can be ignored when checking for an additional cutoff or closure.
    outside = page.text
    for b in buttons:
        if b.parent.parent is button.parent.parent and "Research Program" in _text(b):
            outside = outside.replace(_text(b.parent), "", 1)
    if (text not in page.text or _all_deadlines(outside) or _date_ranges(outside)
            or re.search(r"\b(?:closed|cancelled|canceled|suspended|postponed|extended|no longer|"
                         r"remote|virtual|hybrid|online|tuition|fees?)\b", text + " " + outside, re.I)):
        return None
    lines = [_text(node) for node in panel.select("p,li")]
    calendar = _calendar(text, lines)
    applications = [a for a in panel.select("a[href]") if _text(a) == "Application"]
    if (not calendar or len(applications) != 1 or applications[0].has_attr("disabled")
            or applications[0].get("aria-disabled") == "true"
            or not re.fullmatch(r"https://apply\.interfolio\.com/\d+", applications[0]["href"])):
        return None
    intro = re.search(r"\bLocated in ([A-Z][\w -]{2,35}), this paid research program [^.]{10,240}\. "
                      r"All participants will conduct research in [^.]{2,70} Lab\.", text)
    project = re.search(r"\bCollaborate with their assigned program mentor [^.]{2,120} research projects\.", text)
    stipend = [s for s in lines if s.startswith("Selected undergraduates will receive a stipend of $")]
    audience = re.search(r"\bWe welcome applications from full-time undergraduate students, [^?]{1,570}?"
                         r"must be at least \d{2} years old at the start of the program\.", text)
    if not intro or not project or not audience or len(stipend) != 1:
        return None
    weeks = re.search(r"\$\d[\d,]* per month for (\w+) weeks of full-time research", stipend[0])
    travel = re.search(rf"\bNo, travel to and from ({re.escape(intro[1])}, [A-Z]{{2}}), is not covered "
                       r"by the program and is the responsibility of the student\.", text)
    organization = page.source.name.removesuffix(" Summer Research Program")
    if (not weeks or not travel or text.count("$") != 1 or not organization.startswith("University of ")
            or not (parts := organization.partition(" Institute for "))[1]
            or f"Institute for {parts[2]} at the {parts[0]}" not in text
            or not stipend[0].endswith("The program covers housing costs.")
            or not 0 <= 7 * WEEKS.get(weeks[1], 0) - (calendar["end_date"] - calendar["start_date"]).days - 1 <= 2):
        return None
    fields = dict(calendar, registered_cohort=True, programme_confirmed=True, labelled_period=True,
                  title=page.source.name, organizer=organization, location=travel[1], mode="in-person",
                  mode_evidence=intro[0], attendance_quote=intro[0], supervised_project_evidence=project[0],
                  application_link=applications[0]["href"], eligibility=audience[0], summary=intro[0],
                  funding_available=True, funding_type=["stipend", "accommodation support"],
                  funding_evidence=stipend[0], funding_scope=travel[0])
    return replace(page, text=text, title=page.source.name, html=str(button.parent)), fields
