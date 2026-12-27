from datetime import date

import pytest

from research_school_radar.discovery_content import discovery_overrides, prepare_discovery_page
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.publication import is_display_candidate
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 28)
FIELD = "<li>GEOG 340 (field)<br>June 2 - June 27&nbsp;(Island arrival and departure dates)</li>"
PREP = "<li>GEOG 330<br>Classes on campus prior to field departure</li>"
HTML = f"""<main><h1>Geography Field School 2027</h1>
<p>Location: Port and Ridge, Island<br></p><p>Students will conduct site surveys.</p>
<p>Program Costs:</p>
<ul><li>Standard university tuition for 9 credits</li><li>Field school fees: $2,100 - $2,355</li>
<li>Students pay for airfare and meals.</li></ul>
<p>Dates &amp; Times:</p><ul>{PREP}{FIELD}</ul>
<p>Applications due: January 25, 2027<br>Letters of reference due: February 1, 2027</p></main>"""


def _page(html):
    source = Source("Discovery: misleading title 2028", "https://geo.example.edu/call",
                    "discovery", "global", "search_result")
    return prepare_discovery_page(Page(source.url, "", "", html, source, DAY))


def test_field_period_is_quoted_with_the_unresolved_campus_component_and_extra_tuition():
    page = _page(HTML)
    with evaluation_date(DAY):
        row = extract_candidate(page, {})
        assert (row.start_date, row.end_date, row.duration_days) == (date(2027, 6, 2), date(2027, 6, 27), 26)
        assert row.deadline == date(2027, 1, 25)
        assert row.location == "Port and Ridge, Island"
        assert row.duration_evidence in page.text and "on campus" in row.duration_evidence
        assert "June 2 - June 27 (Island arrival and departure dates)" in row.duration_evidence
        assert not row.fee and row.fee_eur is None and row.fee_evidence in page.text
        assert "tuition" in row.fee_evidence and "$2,100 - $2,355" in row.fee_evidence
        assert not row.sessions and row.source_conflicts
        row.discovery_verified = True
        assert not is_display_candidate(apply_hard_filters(row, {}))


@pytest.mark.parametrize("html", [
    HTML.replace("School 2027", "School"),
    HTML.replace("School 2027", "School 2026 / 2027"),
    HTML.replace("June 27", "June 27, 2026"),
    HTML.replace("June 27", "June 31"),
    HTML.replace("June 27", "June 1"),
    HTML.replace(FIELD, FIELD + FIELD),
    HTML.replace(FIELD, FIELD.replace("<li>", "<li hidden>")),
    HTML.replace(PREP, ""),
    HTML.replace("arrival and departure", "hotel booking"),
    HTML.replace("(field)", "(lecture)"),
    HTML.replace("Dates &amp; Times", "Last year's schedule"),
    HTML.replace("Field School", "Conference"),
])
def test_ambiguous_or_unrelated_schedule_cannot_inherit_a_year_or_teaching_dates(html):
    assert "start_date" not in discovery_overrides(_page(html))


def test_included_tuition_must_not_be_classified_as_a_separate_charge():
    result = discovery_overrides(_page(HTML.replace("for 9 credits", "is included")))
    assert "fee_evidence" not in result
    assert len(result["source_conflicts"]) == 1


def test_an_explicit_field_year_still_leaves_campus_dates_unverified():
    page = _page(HTML.replace("June 27", "June 27, 2027").replace("for 9 credits", "is waived"))
    with evaluation_date(DAY):
        row = extract_candidate(page, {})
        assert row.start_date == date(2027, 6, 2)
        assert any("on-campus" in note for note in row.source_conflicts)
        assert not is_display_candidate(apply_hard_filters(row, {}))
