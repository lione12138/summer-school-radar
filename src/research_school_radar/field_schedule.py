"""Preserve the field portion of a split curriculum as review evidence."""
from __future__ import annotations

import re

from .date_extraction import _date_ranges, _jsonld_events
from .edition_links import visible_programme_html
from .models import Page
from .utils import clean_space


_SCHEDULE = re.compile(r"(?:dates(?: (?:&|and) times)?|(?:course |field school )?schedule):?", re.I)
_PREPARATION = re.compile(r"\bon[- ]campus (?:prior to|before) field departure\b", re.I)
_FIELD = re.compile(
    r"\(field(?: component|work)?\) (.{5,45}) \(([^()]{2,60}) arrival and departure dates\)$", re.I,
)


def field_component(page: Page) -> dict:
    """Do not treat successive campus and field classes as selectable sessions."""
    if (page.stale_if_error or not re.search(r"\bfield school\b", page.title, re.I)
            or page.title not in page.text or not _PREPARATION.search(page.text)):
        return {}

    schedules, costs = [], []
    for block in visible_programme_html(page).select("ul, ol"):
        label = block.find_previous_sibling()
        quote = clean_space(block.get_text(" "))
        if not label or not quote or quote not in page.text:
            continue
        heading = clean_space(label.get_text(" "))
        rows = [clean_space(li.get_text(" ")) for li in block.find_all("li", recursive=False)]
        if _SCHEDULE.fullmatch(heading):
            schedules.append((quote, rows))
        elif (re.fullmatch(r"(?:program(?:me)?|field school) (?:costs|fees):?", heading, re.I)
                and any(re.match(r"standard\b[^.]{0,50}\btuition\b", row, re.I) for row in rows)
                and any(re.match(r"field school fees?\s*:", row, re.I) for row in rows)
                and not re.search(r"\b(?:included|waived|no additional fee)\b", quote, re.I)):
            costs.append(quote)

    result: dict = {}
    if len(costs) == 1:
        # The field charge is additional to tuition. Do not convert a bare
        # dollar symbol as USD or expose one instalment as the total.
        result.update(fee="", fee_eur=None, fee_evidence=costs[0],
                      source_conflicts=["Standard tuition is separate from the field fee. Total cost is unverified."])

    if len(schedules) != 1:
        return result
    quote, rows = schedules[0]
    fields = [row for row in rows if re.search(r"\(field(?: component|work)?\)", row, re.I)]
    if len(fields) != 1 or not (field := _FIELD.search(fields[0])):
        return result
    if not any(_PREPARATION.search(row) for row in rows[:rows.index(fields[0])]):
        return result

    # Keep the scope warning even when another parser finds an explicit range.
    result.setdefault("source_conflicts", []).append(
        "The field period excludes earlier on-campus classes. Verify the full schedule."
    )
    years = re.findall(r"\b20\d{2}\b", page.title)
    if len(years) != 1 or _date_ranges(page.text) or _jsonld_events(page.html):
        return result
    # Only the visible school heading can supply the missing edition year.
    span = f"{field[1]}, {years[0]}"
    periods = _date_ranges(span)
    if len(periods) != 1 or periods[0][2] != span:
        return result
    start, end, _ = periods[0]
    result.update(start_date=start, end_date=end, duration_evidence=quote)
    locations = re.findall(rf"\bLocation: ([^.:;]{{2,65}}, {re.escape(field[2])})\b", page.text)
    if len(locations) == 1:
        result["location"] = locations[0]
    return result
