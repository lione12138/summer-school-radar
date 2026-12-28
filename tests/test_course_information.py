"""Single-course facts must not be confused with navigation or early-bird offers."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.provider_content import labelled_school
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml


TODAY = date(2026, 12, 29)
PROFILE = load_yaml(Path("config/profile.yaml"))
TITLE = "Advanced Thin Film Physics"
TABLE = """<table>
    <thead><tr><th>Course dates</th><th>2–13 August 2027, (two-week course, 10 study days)</th></tr></thead>
    <tbody><tr><th>Course fee</th><td>600 EUR</td></tr>
    <tr><th>Course format</th><td>summer course</td></tr>
    <tr><th>Study group</th><td>Bachelor's, master's and PhD students</td></tr>
    <tr><th>Study field</th><td>Materials science and chemistry</td></tr>
    <tr><th>Location</th><td>Laboratory of Physics, Campus 5, Tartu</td></tr></tbody></table>"""
HTML = f"""<title>{TITLE} | University</title>
    <nav><ul><li><a>Doctoral programmes and centres</a></li></ul></nav>
    <h1>{TITLE}</h1><p>University Summer School</p>
    {TABLE}
    <div>Applications open 15 March – 20 April 2027. Apply by 21 March for a 10% discount on the course fee.</div>
    <p>Online application form. Proof of payment of the application fee (25 EUR)</p>
    <ul><li>The application fee of 25 EUR must be paid by the application deadline (20 April) at the latest.
    The application fee is non-refundable.</li>
    <li>The course fee is <strong>6</strong>00 EUR. Includes: study materials. Not included: meals and travel.</li></ul>
    <aside>Future study options Physics The Physics programme is a 1-year online programme for teachers.
    Read more about MSc in Physics</aside>"""


def page(html=HTML):
    source = Source("University", "https://example.edu/thin-films", "1", "Europe", "research_training_provider",
                    programme_key="thin-films", health_id="thin-films", follow_links=False)
    soup = BeautifulSoup(html, "html.parser")
    return Page(source.url, soup.title.get_text(), clean_space(soup.get_text(" ")), html, source, TODAY)


@pytest.mark.parametrize("day,status,tier", [
    (TODAY, "not_open", ""),
    (date(2027, 3, 25), "open", "self-funded"),
    (date(2027, 5, 1), "closed", ""),
])
def test_table_distinguishes_admissions_discount_and_required_cost(day, status, tier):
    original = page()
    with evaluation_date(day):
        row = apply_hard_filters(extract_candidate(original, PROFILE, as_of=day), PROFILE)
        assert row.title == TITLE
        assert (row.start_date, row.end_date) == (date(2027, 8, 2), date(2027, 8, 13))
        assert (row.application_opens, row.deadline) == (date(2027, 3, 15), date(2027, 4, 20))
        assert row.deadline_status == status and public_tier(row) == tier
        assert row.mode == "in-person" and "Tartu" in row.location
        assert row.fee_eur == 625 and "600 EUR" in row.fee and "25 EUR" in row.fee
        assert "10% discount" in row.deadline_evidence and not row.funding_available
        assert "non-refundable" in row.fee_evidence
        for quote in (row.duration_evidence, row.opening_evidence, row.deadline_evidence,
                      row.mode_evidence, row.fee_evidence, row.eligibility):
            assert quote and quote in original.text


@pytest.mark.parametrize("html", [
    HTML + TABLE,
    HTML.replace("600 EUR", "600 EUR for one week, 850 EUR for two weeks"),
    HTML.replace("600 EUR", "800 EUR"),
    HTML + "<p>Additional mandatory fee: EUR 200.</p>",
    HTML.replace("25 EUR must", "15 EUR must"),
    HTML.replace("2–13 August 2027", "2–6 August 2027 or 2–13 August 2027"),
    HTML.replace("20 April 2027", "20 September 2027"),
    HTML.replace("<table>", "<table hidden>"),
    HTML.replace("<div>Applications", "<div aria-hidden='true'>Applications"),
    HTML.replace("summer course", "online course"),
    HTML + "<p>Application deadline: 12 March 2027.</p>",
    HTML + "<p>Applications are closed.</p>",
])
def test_ambiguous_terms_do_not_unlock_course_from_navigation(html):
    assert not labelled_school(page(html))
    assert extract_candidate(page(html), PROFILE, as_of=TODAY) is None


def test_only_verified_registry_pages_allow_named_course_table():
    p = page()
    assert not labelled_school(replace(p, stale_if_error=True))
    assert not labelled_school(replace(p, source=replace(p.source, layer="discovery")))
    assert not labelled_school(replace(p, text=p.text.replace("25 EUR", "85 EUR")))


def test_remote_teaching_requires_a_separate_attendance_check():
    p = page(HTML + "<p>Join an online lecture and a practical session.</p>")
    with evaluation_date(date(2027, 3, 28)):
        row = apply_hard_filters(extract_candidate(p, PROFILE), PROFILE)
        assert row.mode == "uncertain" and row.deadline_status == "open"
        assert not public_tier(row)
