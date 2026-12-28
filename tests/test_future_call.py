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
           "future_call_signal": "stale", **fields}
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
