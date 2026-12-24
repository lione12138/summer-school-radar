"""Frozen training-page structures from previously silent providers."""
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.date_extraction import _all_deadlines, _date_ranges
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.location_extraction import _extract_location
from research_school_radar.models import Page, Source
from research_school_radar.parse import candidate_links, looks_like_opportunity_page
from research_school_radar.publication import is_display_candidate


DAY = date(2026, 12, 24)


def _page(html, title="Home", kind="summer_school"):
    source = Source("Institute", "https://research.example.edu/", "1", "Europe", kind)
    return Page(source.url, title, BeautifulSoup(html, "html.parser").get_text(" ", strip=True), html, source, DAY)


@pytest.mark.parametrize("span,start,end", [
    ("Machine Learning Summer School 2027 August 30th - September 3rd", (8, 30), (9, 3)),
    ("DHSI 2027 will take place from June 14 to 18!", (6, 14), (6, 18)),
    ("IQMR 2027 will run from June 14-25", (6, 14), (6, 25)),
])
def test_edition_preceding_an_explicit_teaching_span(span, start, end):
    (first, last, evidence), = _date_ranges(span)
    assert (first, last) == (date(2027, *start), date(2027, *end))
    assert evidence in span and "2027" in evidence


@pytest.mark.parametrize("label", [
    "Registration 2027 will run from June 4-8",
    "Applications for Summer School 2027 August 30 - September 3",
    "Summer School 2027 February 29 – March 3",
    "Summer School 2027 August 30 - September 3, 2026",
    "Conference 2027 August 30 - September 3",
    "2027 August 30 - September 3",
    "DHSI 2027 will take place from June 14 to 18 weeks",
])
def test_no_year_prefix_guesses_for_logistics_and_other_events(label):
    assert all(start.year != 2027 for start, _, _ in _date_ranges(label))


def test_contributor_deadline_is_not_a_participant_deadline():
    text = "Deadline for submitting a course proposal March 12, 2027. Application deadline: April 20, 2027."
    assert _all_deadlines(text, date(2027, 9, 1)) == [(date(2027, 4, 20), "Application deadline: April 20, 2027")]


def test_dated_announcement_does_not_inherit_a_registration_deadline():
    page = _page("""<h1>Machine Learning Summer School 2027 August 30th - September 3rd Barcelona, Spain</h1>
    <p>Lectures and practical sessions. The school will take place in Barcelona, Spain
    between August 30th and September 3rd.</p>""")
    candidate = extract_candidate(page, {}, as_of=DAY)
    assert candidate and candidate.duration_days == 5 and candidate.deadline is None
    assert candidate.title == "Machine Learning Summer School 2027"
    assert candidate.location == "Barcelona, Spain"
    assert not is_display_candidate(apply_hard_filters(candidate, {}))


def test_between_places_is_not_an_event_date():
    text = "The school will take place in Nyon between Geneva and Lausanne."
    assert _extract_location("", text, "Europe") == "Nyon between Geneva and Lausanne"


def test_dated_same_site_announcement_outranks_past_news_and_home_alias():
    html = """<h1>Digital Humanities Summer Institute</h1>
        <a href="https://research.example.edu">Digital Humanities Summer Institute</a>
        <a href="/archive">DHSI 2026 will run from June 14-18</a>
        <a href="https://other.edu/2027">OTHER 2027 will run from June 14-18</a>
        <a href="/dates">DHSI 2027 will take place from June 14 to 18!</a>
        <a href="/adverts">A discount for members</a>"""
    assert candidate_links(_page(html), limit=1) == ["https://research.example.edu/dates"]
    assert "https://research.example.edu" not in candidate_links(_page(html))


def test_single_dated_doctoral_training_detail_has_its_own_title():
    title = "Doctoral Training: Physics with Trapped Charged Particles"
    index = _page(f'<a href="/programme/2027/course">{title}</a>')
    assert candidate_links(index) == ["https://research.example.edu/programme/2027/course"]
    page = _page(f"""<h1>School of Physics Since 1951</h1><main>{title}
        Training session January 11, 2027 - January 22, 2027. Lectures and tutorials.</main>""",
                 title + " - School of Physics")
    assert looks_like_opportunity_page(page)
    record = extract_candidate(page, {}, as_of=DAY)
    assert record and record.title.startswith(title)
    assert record.duration_days == 12 and record.deadline is None
    assert not is_display_candidate(apply_hard_filters(record, {}))


@pytest.mark.parametrize("text", [
    "Training session January 11, 2027 - January 22, 2027. PhD positions and lectures.",
    "Training session January 11, 2027 - January 22, 2027. Academic workshop.",
    "Lectures and tutorials.",
])
def test_recruitment_or_generic_doctoral_training_does_not_qualify(text):
    title = "Doctoral Training: Physics"
    assert not extract_candidate(_page(title + ". " + text, title), {}, as_of=DAY)
