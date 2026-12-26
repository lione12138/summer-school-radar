"""Offline regression cases for the expanded official registry."""
from datetime import date

import pytest

from research_school_radar.date_extraction import _all_deadlines, _date_ranges, _extract_deadline
from research_school_radar.extract import _deadline_status_from_text, _extract_title, sample_candidate
from research_school_radar.fee_extraction import _extract_fee, _fee_to_eur
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_evidence import AWARD_RESTRICTION
from research_school_radar.models import Page, Source
from research_school_radar.parse import is_excluded_programme
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.programme_scope import research_cohort_evidence
from research_school_radar.publication import is_found_opportunity
from research_school_radar.run_date import evaluation_date


def _page(title, text, html=""):
    source = Source("Example University", "https://example.edu/school", "1", "global",
                    "research_training_provider", programme_key="example-school", follow_links=False)
    return Page(source.url, title, text, html or f"<main><p>{text}</p></main>", source, date(2026, 12, 26))


def test_registered_cohort_keeps_three_milestones_separate():
    title = "Embodied Robotics REU Site"
    text = (
        "Postdoctoral Programs. Embodied Robotics REU Site at Example University. "
        "Students will be paired with mentors specializing in robotics research. "
        "Applications for Summer 2027 are due January 29, 2027. "
        "Application Deadline: Applications will be accepted from Nov. 2, 2026 - Jan. 29, 2027. "
        "Start Date: June 1, 2027 End Date: August 5, 2027"
    )
    html = f"<h1>Search</h1><h1>Summer 2026 Students</h1><main><h1>Home {title}</h1><p>{text}</p></main>"
    page = _page("Research", text, html)
    assert _extract_title(page) == title
    assert [d for d, _ in _all_deadlines(text)] == [date(2027, 1, 29)]
    with evaluation_date(page.fetched_at):
        row, = extract_with_programme_evidence([page], {})
    assert row.title == title and row.identity_key == "example-school:2027"
    assert (row.start_date, row.end_date) == (date(2027, 6, 1), date(2027, 8, 5))
    assert row.deadline == date(2027, 1, 29)


def test_cohort_schedule_requires_adjacent_endpoints():
    call = "University Summer Research Program. Dates and Deadlines "
    dates = "2027 program dates: Tuesday, June 1 (Orientation) to Friday, August 6 (Final Presentations)"
    assert _date_ranges(call + dates) == [(date(2027, 6, 1), date(2027, 8, 6), dates.split(" (Final")[0])]
    assert not _date_ranges(call + "Application Start Date: June 1, 2027 End Date: July 2, 2027")
    assert not _date_ranges(call + "Start Date: June 1, 2027. Another cohort. End Date: July 2, 2027")
    assert not _date_ranges(call + dates + " " + dates.replace("2027", "2028"))
    assert not _date_ranges(call + "Applications will be accepted from May 1, 2027 to June 1, 2027")


def test_programme_deadlines_require_application_context():
    assert _extract_deadline("Application Materials Due: February 1, 2027") == date(2027, 2, 1)
    assert _extract_deadline("Applications must be submitted before January 15, 2027.") == date(2027, 1, 15)
    assert not _all_deadlines("Visa applications must be submitted before January 15, 2027.")
    assert not _all_deadlines("Scholarship applications are accepted from May 1, 2027 to June 1, 2027.")
    assert not _all_deadlines("Applications for Summer 2026 are due January 1, 2026.", date(2027, 6, 1))
    assert not _all_deadlines("Application deadline: Applications are accepted from May 1, 2027 to April 1, 2027.")


def test_mentor_evidence_still_rejects_jobs_and_recruitment():
    text = "Example University Summer REU 2027. Apply by January for 10 weeks of faculty-mentored research."
    assert research_cohort_evidence(text)
    assert not research_cohort_evidence(text.replace("faculty-mentored research", "faculty lectures"))
    assert not research_cohort_evidence(text + " Company summer internships.")
    assert not research_cohort_evidence(text + " For high school students.")
    assert not is_excluded_programme(text + " Must be enrolled in a degree program leading to a baccalaureate.")
    assert is_excluded_programme(text + " Apply to our doctoral program.")


@pytest.mark.parametrize("benefit", [
    "Faculty mentors are eligible to receive $1,000 in their research account.",
    "Travel costs to/from Bozeman, $1,000 for meals, and residence hall lodging will be provided.",
])
def test_transfers_and_meal_allowances_are_not_fees(benefit):
    assert not _extract_fee(benefit)
    assert "250" in _extract_fee(benefit + " Registration fee: EUR 250.")
    assert AWARD_RESTRICTION.search("Funding available with particular attention to underrepresented groups.")


def test_advanced_school_uses_visible_venue_and_support():
    title = "Marine Science Advanced School 2027"
    text = (f"{title} Scientific programme. When 11–20 May 2027 Where Ubatuba, Brazil How to apply "
            "Application deadline: 10 January 2027. No costs for selected students: ABC covers travel, "
            "accommodation and meals for all selected participants.")
    page = _page(title, text)
    with evaluation_date(page.fetched_at):
        row, = extract_with_programme_evidence([page], {})
        assert not extract_with_programme_evidence([_page(title, text.replace("May 2027", "May 2026"))], {})
    assert row.location == "Ubatuba, Brazil"
    assert row.funding_evidence in text and row.funding_available
    assert row.mode_evidence in text and row.mode == "in-person"


def test_expression_of_interest_does_not_open_applications():
    text = ("Applications close on 14 May 2027. This is not an application form and does not constitute "
            "an offer of admission. We'll be in touch once the application portal opens.")
    day = date(2026, 12, 26)
    deadline = date(2027, 5, 14)
    assert _deadline_status_from_text(text, deadline, as_of=day) == "not_open"
    assert _deadline_status_from_text("Applications are open. Apply now.", deadline, as_of=day) == "open"


def test_compact_currency_amount_cannot_fall_through_to_ordinary_directory():
    fee = _extract_fee("Full Course Fees : SGD2,725.00 (incl. GST)* *Does not include meals.")
    assert "SGD2,725.00 (incl. GST)" in fee
    assert _fee_to_eur(fee, {"financial_access": {"approximate_currency_to_eur": {"SGD": 0.72}}}) == 1962
    with evaluation_date(date(2026, 12, 26)):
        row = sample_candidate({})
        row.source_layer = "1"
        row.funding_available, row.funding_type, row.funding_evidence = None, [], ""
        row.fee, row.fee_eur = "", None
        apply_hard_filters(row, {})
        assert is_found_opportunity(row)
        row.fee = "SGD2,725.00 (incl"
        assert not is_found_opportunity(row)
