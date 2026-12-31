from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.deadline_clock import timed_deadline_evidence
from research_school_radar.extract import extract_candidate
from research_school_radar.models import Page, Source
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_cutoff import application_cutoff


def programme(announcement):
    url = "https://training.example.edu/summer-school"
    source = Source("Example", url, "1", "North America", "research_training_provider",
                    follow_links=False, programme_key="research", health_id="research")
    name = "Physics Summer School 2027"
    text = f"{name}. In-person, July 10-20, 2027. Application form. {announcement}"
    return Page(url, name, text, f"<main>{text}</main>", source, date(2027, 1, 1))


@pytest.mark.parametrize("notice,reminder,local", [
    ("Application Deadline: January 3, 2027 at 5:00pm CST", "", "2027-01-04 07:00"),
    ("Application deadline February 15, 2027 4:00pm ET.", "", "2027-02-16 05:00"),
    ("Application Deadline: Sunday, February 14, 2027 (11:59 PM, U.S. Pacific Standard Time).",
     "", "2027-02-15 15:59"),
    ("All applications and the Letter of Good Standing submission must be complete and received by the "
     "application deadline, which is January 29, 2027 at 11:59 p.m. EST.",
     " Our application will close on January 29, 2027.", "2027-01-30 12:59"),
])
def test_keep_the_precise_official_statement_during_extraction(notice, reminder, local):
    with evaluation_date(date(2027, 1, 1)):
        record = extract_candidate(programme(notice + reminder), {})
        assert record.deadline_evidence == notice
        if "CST" in notice:
            record = replace(record, location="College Station, Texas")
        assert application_cutoff(record)["beijing"] == local


def test_second_day_does_not_supply_a_precise_cutoff():
    with evaluation_date(date(2027, 1, 1)):
        record = extract_candidate(programme("Application Deadline: February 10, 2027 at 4:00 pm ET. "
                                             "Application Deadline: February 14, 2027 at 5:00 pm ET."), {})
        assert "other dates listed" in record.deadline_evidence
        assert application_cutoff(record) is None


@pytest.mark.parametrize("context", [
    "{}. Applications are due by 8:00 pm ET February 10, 2027.",
    "{}. Extended to 8:00 pm ET.",
    "{}. Revised deadline at 8 p.m. (Eastern Time) on February 10, 2027.",
    "{} – for funding only.", "{}; for scholarship applicants only.",
    "International Student {}", "Early bird {}", "Early-bird {}", "Domestic applicants only — {}",
])
def test_scoped_or_conflicting_clocks_keep_the_date_only(context):
    prior = "Application Deadline: February 10, 2027"
    notice = context.format(prior + " at 4:00 pm ET")
    with evaluation_date(date(2027, 1, 1)):
        record = extract_candidate(programme(notice), {})
        assert record.deadline == date(2027, 2, 10)
        assert record.deadline_evidence == prior
        assert application_cutoff(record) is None


def test_preserve_the_period_zone_only_when_both_endpoints_match():
    opens, closes = date(2026, 11, 30), date(2027, 1, 8)
    prior = "Application period: 1 pm on November 30, 2026, to 5 pm on January 8, 2027"
    quote = prior + " (JST)"
    page = programme("Application Deadline 5 pm on January 8, 2027. International Summer Program " + quote)
    assert timed_deadline_evidence(page, closes, prior, opens) == quote
    assert timed_deadline_evidence(page, closes, prior, None) == prior
    assert timed_deadline_evidence(page, date(2027, 1, 9), prior, opens) == prior
    other_time = programme(quote + " Application Deadline 4 pm on January 8, 2027")
    assert timed_deadline_evidence(other_time, closes, prior, opens) == prior
    other_zone = programme(quote + " Application Deadline 5 pm on January 8, 2027 (CET)")
    assert timed_deadline_evidence(other_zone, closes, prior, opens) == prior
    with evaluation_date(date(2027, 1, 1)):
        record = extract_candidate(programme("Application Deadline: January 8, 2027"), {})
        record = replace(record, application_opens=opens, deadline_evidence=quote)
        assert application_cutoff(record)["beijing"] == "2027-01-08 16:00"
        assert application_cutoff(replace(record, deadline_evidence=prior)) is None


def test_enrich_only_a_fresh_visible_unambiguous_student_notice():
    deadline = date(2027, 1, 3)
    prior = "Application Deadline: January 3, 2027"
    quote = prior + " at 5:00pm CST"
    page = programme(quote)
    for bad in (
        replace(page, stale_if_error=True), replace(page, source=replace(page.source, layer="discovery")),
        replace(page, html=f"<main>{prior}<del> at 5:00pm CST</del></main>"),
        programme("Scholarship: " + quote), programme(quote + " for funding"),
        programme(quote + " or 6:00pm EST"), programme(quote + ". Apply by January 3, 2027 at 3 pm ET"),
        programme(quote + ". " + quote), programme(prior + " at 5:00pm"),
    ):
        assert timed_deadline_evidence(bad, deadline, prior, None) == prior
