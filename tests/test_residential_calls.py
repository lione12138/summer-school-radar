"""Official research training directories, restricted benefits and application windows."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.cli import _load_sources
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_evidence import benefit_facts
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page
from research_school_radar.page_validation import require_content_page
from research_school_radar.parse import candidate_links
from research_school_radar.publication import is_upcoming_candidate, public_tier
from research_school_radar.registered_call import labelled_call
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml


DAY = date(2026, 12, 26)
PROFILE = load_yaml(Path("config/profile.yaml"))
SOURCES = {s.name: s for s in _load_sources(Path("config/sources.yaml"))}
FHL = "Friday Harbor Laboratories"
BENEFIT = ("Participants will be provided with financial support to meet costs of "
           "room, board and round trip travel, plus a stipend ($600/week).")
TIMELINE = f"""
    <h1>Research (REU) Internships</h1><h2>REU-Blinks Program for Undergraduates</h2>
    <h3>Timeline for 2027 REU Applications</h3><table>
      <tr><td>Mentor list</td><td>January 1, 2027</td></tr>
      <tr><td>Applications open in the NSF ETAP Portal</td><td>January 11, 2027</td></tr>
      <tr><td>Applications close in the NSF ETAP Portal</td><td>February 12, 2027</td></tr>
      <tr><td>Confirm participation</td><td>March 18, 2027</td></tr>
    </table>
    <h3>2027 Program Dates: June 13th through August 7th</h3>
    <h3>Program Description</h3><p>In this summer REU we host students for marine science research projects.</p>
    <p>Our interns will participate in seminars and life in the student dorms.</p>
    <p>Projects Summer 2026</p>
    <h3>The Setting</h3><p>Friday Harbor Laboratories (FHL) is University of Washington’s marine field research station.</p>
    <h3>Financial Support</h3><p>{BENEFIT}</p>
    <h3>Eligibility</h3><p>The NSF REU Site grant supports U.S. citizens or permanent residents.
    Another award allows non-US citizens. The University of Washington welcomes students.</p>
    <a href="https://etap.nsf.gov/award/123/opportunity/456">Apply Through the NSF ETAP Portal</a>
    <p>Applications are due on February 12, 2027.</p>"""


def page(source, html, title="Research (REU) Internships"):
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(SOURCES[source].url, title, text, html, SOURCES[source], DAY)


def test_reu_timeline_separates_eligibility_opening_application_and_confirming_a_place():
    call = page(FHL, TIMELINE)
    assert not call.source.follow_links
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(call, PROFILE), PROFILE)
        assert is_upcoming_candidate(row) and not public_tier(row)
        assert row.location == FHL and row.organizer == "University of Washington"
        assert row.application_opens == date(2027, 1, 11)
        assert row.deadline == date(2027, 2, 12)
        assert (row.start_date, row.end_date) == (date(2027, 6, 13), date(2027, 8, 7))
        assert "non-US citizens" in row.eligibility
        assert row.fee_eur is None and row.funding_evidence == BENEFIT
        for claim in [row.opening_evidence, row.duration_evidence, row.deadline_evidence, row.mode_evidence]:
            assert claim and claim in call.text
        terms = financial_terms(row)
        assert (terms.accommodation, terms.meals, terms.travel_support) == ("covered", "covered", "offered")
    with evaluation_date(date(2027, 1, 11)):
        assert public_tier(apply_hard_filters(extract_candidate(call, PROFILE), PROFILE)) == "funded"
    with evaluation_date(date(2027, 2, 13)):
        assert not public_tier(apply_hard_filters(extract_candidate(call, PROFILE), PROFILE))


@pytest.mark.parametrize("before,after", [
    ("2027 Program Dates", "2026 Program Dates"),
    ("Applications are due on February 12", "Applications are due on February 10"),
    ("<table>", "<table hidden>"),
    ("etap.nsf.gov", "etap.nsf.gov.example.org"),
    ("January 11", "March 11"),
    ("will be provided", "will not be provided"),
    ("Financial Support", "Previous Financial Support for 2026"),
    ("Our interns", "Hybrid attendance is allowed. Our interns"),
])
def test_reu_no_composite_made_from_different_editions_or_unverified_terms(before, after):
    assert not labelled_call(page(FHL, TIMELINE.replace(before, after)))


@pytest.mark.parametrize("changed", [
    BENEFIT.replace("will be", "will not be"), "Previously " + BENEFIT,
    BENEFIT.replace("Participants", "Some participants"),
    "The fee covers room, board and round trip travel.",
])
def test_room_and_board_must_be_a_participant_award(changed):
    assert not any(f.benefit in {"accommodation", "meals"} and f.status == "covered"
                   for f in benefit_facts(changed))


def test_residential_assistance_does_not_override_mandatory_cost_ceiling():
    doc = """<main><h1>Valley Advanced School of Space Science Summer Research Course: Astrophysics</h1>
      <h3>Course Structure</h3><p>The course is 5 weeks, with daily lectures and research projects.</p>
      <p>Students are housed in double-occupancy rooms in UCSB student apartments and provided with meals.
      The room and board fee is $2500. There are no other fees or tuition.
      Students who need financial assistance can request it in their course application form.
      A single room costs an extra $1500.</p>
      <p>Dates Jul 19, 2027 - Aug 20, 2027</p>
      <a href="https://herald.kitp.ucsb.edu/activities/qbio-m27/application/new">Apply</a>
      <p>Application deadline is: Feb 1, 2027.</p></main>"""
    call = page("KITP", doc, "| Example Institute")
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(call, PROFILE), PROFILE)
        assert row.fee_eur == 2375 and row.fee_evidence in call.text
        assert financial_terms(row).support_status == "conditional"
        assert not public_tier(row)
        assert not labelled_call(replace(call, html=doc.replace("qbio-m27", "qbio-m26")))
        assert not labelled_call(replace(call, stale_if_error=True))


def test_local_course_cards_rank_one_upcoming_venue_without_borrowing_dates_or_modes():
    listing = page("Physalia Courses", """
        <nav><a href="/courses-workshops/start/">Bioinformatics</a></nav>
        <div><p><a href="models/">Machine Learning</a></p><p><a href="models/">in R</a></p>
        <p>ONLINE, 10-14 May 2027</p></div>
        <div><p><a href="old/">Statistics</a></p><p>Lab (Sweden)</p><p>10-14 May 2026</p></div>
        <div><p><a href="workshop/">Data science workshop</a></p><p>Lab (Sweden)</p><p>10-14 May 2027</p></div>
        <div><p><a href="field/">Modern Methods</a></p><p>Lab (Sweden)</p><p>10-14 May 2027</p></div>
        <div><p><a href="https://other.example.org/course/">Marine Studies</a></p>
        <p>Lab (Sweden)</p><p>11-14 May 2027</p></div>""")
    assert candidate_links(listing) == [listing.url + "field/"]


def test_anubis_challenge_is_not_a_training_listing():
    require_content_page("<title>Summer School</title><p>Anubis: past lectures</p>")
    with pytest.raises(ValueError, match="access challenge"):
        require_content_page("""<title>Making sure you're not a bot!</title>
            <script id="anubis_challenge" type="application/json">{}</script>""")
