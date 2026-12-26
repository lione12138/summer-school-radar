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


def test_edited_calendar_typography_preserves_event_evidence():
    for text, first, last in (
        ("May 24 th – July 30 th , 2027", (5, 24), (7, 30)),
        ("June 7 th through Friday, July 9 th , 2027", (6, 7), (7, 9)),
        ("12-16 July , 2027", (7, 12), (7, 16)),
        ("Jun. 7 – Aug. 6, 2027", (6, 7), (8, 6)),
        ("June 7, 2027 – Aug. 6, 2027", (6, 7), (8, 6)),
    ):
        assert _date_ranges(text) == [(date(2027, *first), date(2027, *last), text)]
        assert not _date_ranges("Registration period: " + text)
        assert not _date_ranges("Hotel booking " + text)


def test_cohort_label_only_governs_its_own_span():
    call = "Example Summer Research Program. "
    for schedule in ("Summer 2027 dates: June 21 to August 27",
                     "program starting June 21 and ending August 27, 2027"):
        assert _date_ranges(call + schedule) == [(date(2027, 6, 21), date(2027, 8, 27), schedule)]
        assert not _date_ranges(call + "Application " + schedule)
    assert not _date_ranges(call + "2027 dates: June 21 to August 27")
    assert not _date_ranges(call + "Summer 2027 dates: June 21 to August 27 or September 1")


def test_registered_science_cohort_requires_supervised_research():
    title = "Neuroscience Summer Scholars Program"
    call = (f"{title} at Example University. Undergraduates receive personalized research mentorship, "
            "conduct laboratory research and present their findings. June 1 – July 30, 2027. "
            "Application deadline: February 2, 2027.")
    row, = extract_with_programme_evidence([_page(title, call)], {})
    assert row.type == "summer_research_programme" and row.deadline == date(2027, 2, 2)
    assert row.title == title
    for bad in (call.replace("conduct laboratory research", "attend a lecture"),
                call + " High school students only.", call + " Flexible dates.",
                call + " June 1 – July 20, 2027.", call.replace("Application deadline", "Payment due")):
        assert not extract_with_programme_evidence([_page(title, bad)], {})


def test_current_registered_title_wins_over_retrospective():
    title = "2027 Lab Research Experience for Undergraduates"
    text = (f"{title} at Example University. Faculty-mentored research. June 1 – July 30, 2027. "
            "Application deadline: February 2, 2027.")
    html = f"<main><h1>Training through our 2026 REU Program</h1><p>{text}</p></main>"
    row, = extract_with_programme_evidence([_page(title + " | Lab", text, html)], {})
    assert row.title == title and row.identity_key == "example-school:2027"


def test_application_heading_needs_a_matching_named_course():
    title = "How To Apply... | Data Science | Example University"
    text = ("The Summer School Data Science, Edition 2027, will take place from 12-16 July , 2027. "
            "Application deadline: February 8, 2027.")
    row, = extract_with_programme_evidence([_page(title, text)], {})
    assert row.title == "Summer School Data Science"


def test_field_camp_needs_geological_fieldwork_and_student_intake():
    title = "Geoscience Field Camp"
    text = (f"{title}. University students complete weekly mapping projects. "
            "May 17 - June 18, 2027. Application deadline: February 8, 2027.")
    row, = extract_with_programme_evidence([_page(title, text)], {})
    assert row.title == title and row.duration_days == 33
    for bad in (text.replace("mapping projects", "hikes"), text + " Youth activities.",
                text.replace("Application deadline", "Payment due")):
        assert not extract_with_programme_evidence([_page(title, bad)], {})


def test_student_income_is_not_an_admission_charge():
    for text in ("Accepted students receive approximately $600 per week in financial support.",
                 "Studentship: £500 per week, paid in two instalments.",
                 "Each student will receive a maximum award of $7,000.",
                 "Research at no cost to them - and publish more than 400 peer-reviewed publications."):
        assert not _extract_fee(text)
        assert "850" in _extract_fee(text + " Registration fee: €850.")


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
