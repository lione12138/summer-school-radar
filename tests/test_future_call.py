from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.future_call import future_call_signal
from research_school_radar.models import Page, Source
from research_school_radar.run_date import evaluation_date
from research_school_radar.source_yield import summarize_yield
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 28)
SOURCE = Source("Methods", "https://school.example.edu/home", "1", "Europe", "university")
DATES = "School dates: July 2-9, 2027."
ROUTE = '<a href="/private-form?session=identifier">Apply now</a>'


def page(content="", dates=DATES, stale=False):
    html = f"<main>{dates} {content}</main>"
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(SOURCE.url, "Summer School", text, html, SOURCE, DAY, stale_if_error=stale)


def summarize(*pages, **fields):
    row = {"name": SOURCE.name, "status": "healthy", "coverage_stage": "no_extraction",
           "future_call_signal": "stale", "application_hint": "old", **fields}
    with evaluation_date(DAY):
        assert summarize_yield([row], pages, {}) == {row["yield_signal"]: 1}
    assert "identifier" not in str(row) and "https" not in str(row)
    return row


@pytest.mark.parametrize("body,expected", [
    ("The deadline for all application materials is 10:00 a.m. on Monday, November 2, 2026.", "closed_deadline"),
    ("Application deadline: December 27, 2026.", "closed_deadline"),
    ("The application deadline is Jan. 22.", "check_dates"),
    ("Applications are open November 16, 2026 through January 8, 2027.", "check_dates"),
    ("Application window January 2–12, 2027. Lab host interest form.", "check_dates"),
    ("Registration details will follow.", "pending_call"),
    ("Applications open on January 4, 2027.", "pending_call"),
    ("Applications for funding closed. Register your interest.", "pending_call"),
    ("Registration to be announced. " + ROUTE, "pending_call"),
    ("Application package deadline: TBA. " + ROUTE, "pending_call"),
    ("Lab host interest form. " + ROUTE, "application_route"),
    ('<a href="https://portal.example.org/start">Student Application Form</a>', "application_route"),
    ("Financial support applications closed on December 1, 2026. " + ROUTE, "application_route"),
    ("Financial support applications closed.", "no_deadline"),
    ('<p hidden>Pre-register now.</p><footer>' + ROUTE + "</footer>", "no_deadline"),
    ('<a href="javascript:alert(0)">Apply here!</a>', "no_deadline"),
    ('<a href="#info">How to apply</a>', "no_deadline"),
    ('<a href="https://[invalid">Register now</a>', "no_deadline"),
    ("Teaching includes practical applications of statistics.", "no_deadline"),
])
def test_empty_future_source_gets_one_private_hint(body, expected):
    row = summarize(page(body))
    assert row["yield_signal"] == "future_dates" and row["future_call_signal"] == expected


def test_no_cross_page_inference_or_stale_hint():
    assert summarize(page(), page(ROUTE, dates=""))["future_call_signal"] == "no_deadline"
    assert summarize(page(), page(ROUTE, stale=True))["future_call_signal"] == "no_deadline"
    assert summarize(page(ROUTE), page("Apply soon."))["future_call_signal"] == "check_dates"
    for row in [summarize(page(ROUTE), status="failed"), summarize(page(ROUTE), public_open_records=1),
                summarize(page(ROUTE), coverage_stage="records_found"), summarize(page(ROUTE), stale_if_error=True),
                summarize(page(ROUTE, dates="")), summarize(page("Application deadline: March 1, 2027."))]:
        assert "future_call_signal" not in row


@pytest.mark.parametrize("body", [
    "Application deadline: December 28, 2026.",
    "Financial support. Applications closed on December 1, 2026.",
    "Applications closed on December 1, 2026 for financial support.",
    "Application deadline: December 1, 2026. Nominations are due by February 28, 2027.",
    "Application deadline: December 1, 2026. Another school August 9-16, 2027.",
])
def test_only_a_single_explicit_elapsed_general_cutoff_can_close(body):
    assert future_call_signal(page(body), DAY) != "closed_deadline"


@pytest.mark.parametrize("body,expected", [
    ("Applications are due December 28, 2026.", "student_deadline"),
    ("Deadline for student applications: 8 February 2027.", "student_deadline"),
    ("Applications for 2027 are open until January 15, 2027.", "student_deadline"),
    ("Application deadline: May 7, 2027. Apply by May 7, 2027.", "student_deadline"),
    ("Applications open January 3, 2027. Applications close March 9, 2027.", "pending_call"),
    ("Applications are not yet open. " + ROUTE, "pending_call"),
    ("Application opens soon.", "pending_call"),
    ("Applications have now closed.", "closed_call"),
    ("Applications are no longer accepted. " + ROUTE, "closed_call"),
    ("Applications of statistics in research.", "keywords_only"),
    (ROUTE, "application_route"),
    ("Funding applications closed. " + ROUTE, "application_route"),
    ("Application deadline: April 8, 2027. Applications closed.", "check_call"),
    ("Applications now open. Applications are not yet open.", "check_call"),
    ("March 1, 2027 Application deadline June 3, 2027 First day", "check_call"),
    ("Application deadline: March 1, 2027. Apply by May 10, 2027.", "check_call"),
    ("Application deadline: February 30, 2027.", "check_call"),
    ("Application deadline: January 15.", "check_call"),
    ("Applications closed on March 2, 2027.", "check_call"),
    ("Apply by February 1.", "check_call"),
    ("Deadline: 03/01/2027", "check_call"),
])
def test_application_only_source_has_one_private_hint(body, expected):
    row = summarize(page(body, dates=""))
    assert row["yield_signal"] == "application_signal"
    assert row["application_hint"] == expected and "future_call_signal" not in row


@pytest.mark.parametrize("body", [
    "Travel grant application deadline: February 15, 2027.",
    "Priority application deadline: January 5, 2027.",
    "Application deadline: January 9, 2027 for financial aid.",
    "Faculty applications close April 1, 2027.",
    "Letters of recommendation: Apply by February 1, 2027.",
    "Grant applications open on April 1, 2027.",
    "Scholarship applications are closed.",
    "Deadline for references: February 1, 2027.",
    "<p>Travel scholarship: " + ROUTE + "</p>",
    '<a href="javascript:bad()">Apply now</a>',
    '<a href="https://[invalid">Apply now</a>',
    '<a href="#apply">Apply now</a>',
    '<div aria-disabled="true">' + ROUTE + "</div>",
    '<div role="navigation">Application deadline January 1, 2027.' + ROUTE + "</div>",
    '<div class="menu">' + ROUTE + "</div><nav>Apply by February 15, 2027.</nav>",
    '<header>' + ROUTE + '</header><p hidden>Applications are closed.</p>',
])
def test_non_student_dates_menus_and_invalid_links_do_not_raise_a_hint(body):
    assert summarize(page(body, dates=""))["application_hint"] == "keywords_only"


def test_application_hints_never_merge_pages_or_survive_ineligible_rows():
    prompt = page(ROUTE, dates="")
    later = page("Apply by May 3, 2027.", dates="")
    assert summarize(prompt, later)["application_hint"] == "check_call"
    assert summarize(prompt, page("Applications closed.", dates="", stale=True))["application_hint"] == "application_route"
    for row in (summarize(prompt, status="failed"), summarize(prompt, stale_if_error=True),
                summarize(prompt, coverage_stage="records_found"), summarize(prompt, public_open_records=1),
                summarize(prompt, page()), summarize(page(ROUTE, dates="", stale=True)),
                summarize(page("Application deadline: January 8, 2027."))):
        assert "application_hint" not in row


def test_remaining_registration_link_does_not_override_an_elapsed_registration_window():
    closed = "Registration is open until 15. November 2026, 23:00 CET. "
    assert summarize(page(closed + ROUTE + closed))["future_call_signal"] == "closed_deadline"
    for text in ("Grant " + closed, "Early bird " + closed, closed + "Deadline: 15 January 2027.",
                 closed + "Registration is open until January 1, 2027.", closed + "New applications are now open.",
                 closed + "Another course March 1–5, 2027."):
        assert future_call_signal(page(text + ROUTE), DAY) != "closed_deadline"


def test_expected_opening_does_not_imply_applications_are_already_accepted():
    notice = ("The application portal for summer 2027 is scheduled to be opened by January 10, 2027 "
              "with an application deadline of February 1, 2027. ")
    assert summarize(page(notice + ROUTE, dates=""))["application_hint"] == "pending_call"
    assert summarize(page("Applications for the next cycle will open soon. " + ROUTE, dates=""))["application_hint"] == "pending_call"
    assert summarize(page(notice + "Applications are now open.", dates=""))["application_hint"] == "check_call"
    assert summarize(page("Scholarship " + notice[4:] + ROUTE, dates=""))["application_hint"] != "pending_call"
