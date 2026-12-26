"""Qualification and financial claims on bounded, explicitly registered calls."""
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from research_school_radar import cli
from research_school_radar.date_extraction import _date_ranges
from research_school_radar.extract import extract_candidate
from research_school_radar.models import Page, Source
from research_school_radar.parse import candidate_links, is_excluded_programme
from research_school_radar.registered_call import labelled_call
from research_school_radar.utils import clean_space

DAY = date(2026, 12, 26)


def page(html):
    source = Source("Engineering", "https://dia.t.example.edu/research/", "1", "global",
                    "research_training_provider", programme_key="engineering")
    soup = BeautifulSoup(html, "html.parser")
    return Page(source.url, soup.h1.get_text(), clean_space(soup.get_text(" ")), html, source, DAY)


def test_later_full_date_does_not_turn_a_range_start_into_a_yearless_deadline():
    call = page("""<h1>NSF REU: Forecasting for Resilience</h1>
        University of River research projects. Summer 2027 Program Dates: June 1 – July 31, 2027
        Location: University of River, Columbia, MO Application Process The application deadline is: February 15, 2027
        Applications must be submitted using the NSF ETAP portal , which will become available later in December.""")
    row = extract_candidate(call, {}, as_of=DAY)
    assert row.deadline == date(2027, 2, 15)
    assert row.start_date == date(2027, 6, 1)
    assert row.deadline_status == "not_open"


def test_application_and_teaching_windows_do_not_mix():
    text = ("Applications for summer 2027 are open from January 1 – February 15, 2027. "
            "Summer school June 1 – July 31, 2027.")
    assert [d[0] for d in _date_ranges(text)] == [date(2027, 6, 1)]
    assert [d[0] for d in _date_ranges(text, application_window=True)] == [date(2027, 1, 1)]


def test_undergraduate_enrolment_is_a_requirement_and_preserves_exceptions():
    call = page("""<h1>Forecast REU Program</h1>
        May 23rd, 2027 - Friday, July 30th, 2027
        Participants will receive a stipend and apartment-style housing on the Valley Tech campus.
        Participants must be U.S. citizens or permanent residents of the U.S. and currently enrolled in an
        undergraduate degree program at a U.S. college or university (including the whole summer).
        Note that students attending universities outside of the U.S. are eligible if they are
        U.S. citizens or permanent residents of the U.S.""")
    assert not is_excluded_programme(call.text)
    assert is_excluded_programme(call.text + " Apply for a PhD position.")
    assert is_excluded_programme(call.text + " Apply for our full-time degree program.")
    result = labelled_call(call)
    assert "outside of the U.S." in result["eligibility"]
    assert result["location"] == "Valley Tech campus"
    assert result["mode_evidence"] in call.text


PORTAL = "https://application.t.example.edu/research/"
TABLE = f"""<h1>Engineering Summer Research Program at the University of River</h1>
    Join research projects at world-leading laboratories at the University of River.
    <p>募集中 Open</p><table>
    <tr><th>Call</th><td>Program 2027</td></tr>
    <tr><th>Program Period<span>期間</span></th><td>June 21 – July 30, 2027</td></tr>
    <tr><th>Eligibility</th><td>Partner universities only</td></tr>
    <tr><th>Application Deadline<span>応募締切</span></th><td>January 15, 2027</td></tr>
    <tr><th>Program Fee</th><td>Free of charge 無料</td></tr>
    <tr><th>Accommodation</th><td>Designated accommodation will be provided free of charge to students
    during the program. All participants will be staying at this accommodation.</td></tr>
    <tr><th>Self-funded</th><td>All other expenses must be covered by the participant, including airfare.</td></tr>
    </table>Online Application System <a href="{PORTAL}">{PORTAL}</a>"""


def test_one_bilingual_call_separates_admission_housing_and_participant_costs():
    p = page(TABLE)
    r = labelled_call(p)
    assert r["start_date"] == date(2027, 6, 21) and r["deadline"] == date(2027, 1, 15)
    assert r["fee_eur"] == 0 and "無料" in r["fee_evidence"]
    assert r["location"] == "University of River" and r["eligibility"] == "Partner universities only"
    assert r["funding_type"] == ["accommodation support"]
    assert "airfare" in r["funding_scope"]
    assert r["application_link"] == PORTAL
    assert not labelled_call(replace(p, source=replace(p.source, layer="discovery")))
    assert not labelled_call(replace(p, stale_if_error=True))
    assert not labelled_call(replace(p, source=replace(p.source, programme_key="")))


@pytest.mark.parametrize("html", [
    TABLE.replace("Open", "Not open"), TABLE.replace("Open", "Closed"), TABLE + TABLE[TABLE.index("<p>"):],
    TABLE.replace("Program 2027", "Program 2026"), TABLE.replace("January", "August"),
    TABLE.replace("<table>", "<table hidden>"), TABLE.replace("June 21", "Hybrid June 21"),
    TABLE.replace("Application Deadline", "Recommendation Deadline"),
])
def test_ambiguous_or_closed_tables_do_not_override_the_main_parser(html):
    assert not labelled_call(page(html))


def test_portal_link_and_free_places_need_unconditional_visible_evidence():
    html = TABLE.replace(PORTAL, "https://other.example/", 1).replace("無料", "only for awardees")
    html = html.replace("this accommodation.", "this accommodation. Subject to availability.")
    result = labelled_call(page(html))
    assert not {"application_link", "fee_eur", "funding_available", "mode"} & result.keys()


def test_conditional_reimbursement_and_room_exclusions_remain_visible():
    aid = page("""<h1>Field Training School</h1>Bursaries Applicants may be eligible for reimbursement
        of travel costs subject to approval. How to apply <del>Admitted students will be provided accommodation.</del>""")
    result = labelled_call(aid)
    assert "subject to approval" in result["funding_evidence"] and "funding_available" not in result
    course = page("""<h1>Social Policy Spring School</h1>
        Applications must be sent by email by February 12, 2027.
        Admitted students will be provided hotel accommodation and lunches.
        Other dinners and travel expenses will not be covered.""")
    r = labelled_call(course)
    assert r["deadline"] == date(2027, 2, 12)
    assert r["funding_type"] == ["accommodation support"]
    assert "will not be covered" in r["funding_evidence"]


def test_registered_call_is_bounded_but_explicit_evidence_is_fetched_once(monkeypatch):
    s = next(s for s in cli._load_sources(Path("config/sources.yaml"))
             if s.programme_key == "bergen-summer-research-school")
    p = replace(page('<h1>Science Summer School</h1><a href="/school">Robotics Winter School</a>'), source=s, url=s.url)
    assert not s.follow_links and candidate_links(p) == []
    assert candidate_links(replace(p, source=replace(s, follow_links=True)))
    requests = []
    def collect(sources, **kwargs):
        requests.extend(url for _, url, _ in sources)
        return [], []
    monkeypatch.setattr(cli, "_collect_linked_sources_serial", collect)
    cli.collect_linked_opportunity_pages([p], 8, max_workers=1)
    assert requests == [s.evidence_urls["application"]] == [s.evidence_urls["fees"]]
