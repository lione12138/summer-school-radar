"""Offline contracts for registered academic cohorts without provider adapters."""
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.research_intake import research_intake
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml


PROFILE = load_yaml(Path("config/profile.yaml"))
AS_OF = date(2026, 12, 28)
URL = "https://training.example.edu/science/"
HOST = "Alpine University"
NAME = HOST + " Science Scholars Program"
TASK = "The accepted applicants will join a faculty’s laboratory and work on a research project."
RUN = "Program period June 4, 2027 – August 5, 2027"
CALL = "Application deadline: 1 February 2027"
SUPPORT = "Science Scholars’ benefits include a stipend, round-trip air travel to Basel, housing and meals."


def _page(*parts):
    source = Source(NAME, URL, "1", "continental Europe", "research_training_provider",
                    health_id="alpine-scholars", programme_key="alpine-scholars", follow_links=False)
    html = f"<title>{NAME}</title><h1>{HOST}</h1>" + "".join(f"<p>{part}</p>" for part in parts)
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(URL, NAME, text, html, source, AS_OF)


def test_confirmed_research_cohort_uses_existing_evidence_join_and_status():
    page = _page(TASK, RUN, CALL, SUPPORT)
    with evaluation_date(AS_OF):
        skips = {}
        row, = extract_with_programme_evidence([page], PROFILE, skips=skips)
        assert not skips and row.type == "summer_research_programme"
        assert (row.start_date, row.end_date) == (date(2027, 6, 4), date(2027, 8, 5))
        assert row.identity_key == "alpine-scholars:2027"
        assert row.deadline == date(2027, 2, 1) and row.deadline_status == "open"
        assert row.organizer == HOST and row.location == "Basel" and row.mode == "in-person"
        assert row.funding_type == ["stipend"] and row.funding_evidence == SUPPORT
        for field in ("duration_evidence", "deadline_evidence", "funding_evidence", "mode_evidence"):
            assert getattr(row, field) and getattr(row, field) in page.text
            assert row.evidence_sources[field] == URL
    with evaluation_date(date(2027, 2, 2)):
        row, = extract_with_programme_evidence([page], PROFILE)
        assert row.deadline_status == "closed"
        assert apply_hard_filters(row, PROFILE).failed_hard_conditions


def test_application_window_is_not_programme_and_no_implicit_venue_or_award():
    window = "Application period 1 pm on November 30, 2026 – 5 pm on January 8, 2027"
    page = _page(TASK, RUN, window, "Application deadline 5 pm on January 8, 2027")
    row = extract_candidate(page, PROFILE, as_of=date(2026, 11, 29))
    assert row.application_opens == date(2026, 11, 30) and row.opening_evidence == window
    assert row.deadline == date(2027, 1, 8) and row.deadline_status == "not_open"
    assert row.start_date == date(2027, 6, 4)
    assert not row.location and row.mode == "uncertain" and row.funding_available is None


def test_future_selection_instructions_and_dorm_price_are_not_the_result_or_tuition():
    page = _page(TASK, RUN, CALL, "Arrival in Osaka June 3, 2027",
                 "If selected, applicants will be required to submit proof of enrolment "
                 "after the selection results are announced.",
                 "Tuition Fee 57,600 JPY Dormitory fee 20,000 – 100,000 JPY per month.",
                 "A limited number of scholarships are available.")
    row = extract_candidate(page, PROFILE, as_of=AS_OF)
    assert row.deadline_status == "open"
    assert row.fee == "57,600 JPY" and row.fee_evidence == "Tuition Fee 57,600 JPY"
    assert row.funding_evidence == "A limited number of scholarships are available."


def test_waived_costs_are_distinct_from_a_later_degree_scholarship():
    page = _page("Summer Research June 23 rd to July 30 th , 2027 Hefei, China Program Introduction",
                 "Conduct research in state-of-the-art labs",
                 "The application deadline has been extended to Saturday, March 20 th , 2027",
                 "Waived fees of tuition, registration and on-campus housing",
                 "Outstanding international participants applying for ABC degree programs "
                 "in the future will be prioritized for scholarships")
    row = extract_candidate(page, PROFILE, as_of=AS_OF)
    assert row.deadline == date(2027, 3, 20)
    assert row.funding_type == ["tuition waiver", "accommodation support"]
    assert "scholarships" not in row.funding_evidence and row.location == "Hefei, China"


@pytest.mark.parametrize("qualification", [
    "for two exceptional applicants only.", "if selected.", "subject to approval.",
    "Tuition fee $3,000.", "Course fee: EUR 4,000.", "Participation fee of £900.",
])
def test_waiver_without_complete_financial_terms_cannot_be_promoted(qualification):
    page = _page(TASK, RUN, CALL, "Waived fees of tuition, registration and on-campus housing " + qualification)
    assert research_intake(page) is None


def test_restricted_funding_and_institution_suffix_survive_the_join():
    restriction = "The primary funding sources are restricted exclusively to U.S. citizens and permanent residents."
    page = _page(TASK, RUN, CALL, "This research program is fully funded.", restriction,
                 "Participants are expected to conduct research full-time and in person on the Alpine campus.")
    host = "National University of Singapore"
    page = replace(page, title=page.title.replace(HOST, host), text=page.text.replace(HOST, host),
                   html=page.html.replace(HOST, host), source=replace(page.source, name=NAME.replace(HOST, host)))
    with evaluation_date(AS_OF):
        row, = extract_with_programme_evidence([page], PROFILE)
        assert row.organizer == host
        assert row.funding_scope in page.text and "restricted exclusively to" in row.funding_scope
        assert public_tier(apply_hard_filters(row, PROFILE)) == "competitive"


@pytest.mark.parametrize("extra", [
    "Application deadline: 20 January 2027", "Program period July 10 – August 23, 2027",
    "Choose your own dates.", "Option to participate remotely.", "Hybrid training.",
    "Applications are closed.", "Applications suspended.", "Industry internship.",
    "Doctoral programme admissions.", "High school students are welcome.",
    "Session B", "Programme cancelled.", "PhD positions available.",
    "The 2027 program is now fully online.", "Applications have been closed.",
    "All places have been filled.", "Applications are no longer accepted.",
])
def test_contradictions_do_not_recover_a_rejected_call(extra):
    assert research_intake(_page(TASK, RUN, CALL, extra)) is None


@pytest.mark.parametrize("task, period, deadline", [
    ("Faculty and research projects", RUN, CALL),
    ("Students will not conduct research in their labs.", RUN, CALL),
    (TASK, "Application window June 4, 2027 – August 5, 2027", CALL),
    (TASK, "Program dates May 1 to May 9, 2027", CALL),
    (TASK, RUN, "Financial aid application deadline: 1 February 2027"),
    (TASK, RUN, "Application deadline: 15 June 2027"),
    (TASK, RUN, "Deadline for references: 1 February 2027"),
    (TASK, RUN, "Applications are welcome."),
    (TASK, RUN, "<span hidden>Application deadline: 1 February 2027</span>"),
])
def test_no_recovery_from_ambiguous_or_missing_signals(task, period, deadline):
    assert research_intake(_page(task, period, deadline)) is None


def test_no_stale_redirected_discovery_or_cross_document_recovery():
    page = _page(TASK, RUN, CALL)
    assert research_intake(replace(page, stale_if_error=True)) is None
    assert research_intake(replace(page, url=URL + "events/")) is None
    for change in (dict(layer="discovery"), dict(follow_links=True), dict(health_id=""),
                   dict(programme_key=""), dict(evidence_urls={"application": URL + "apply"})):
        assert research_intake(replace(page, source=replace(page.source, **change))) is None
