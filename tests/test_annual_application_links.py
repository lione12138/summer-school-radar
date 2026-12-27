from dataclasses import replace
from datetime import date

import pytest
from bs4 import BeautifulSoup

from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.parse import candidate_links
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


TODAY = date(2026, 12, 27)
HOME = "https://example.edu/"
YEAR = '<a href="/2027">DML 2027</a>'
ENROL = '<a href="/2027/register">Register</a>'
COURSE = "10–12 August 2027"


def school(html):
    src = Source("Machine Learning Summer School", HOME, "1", "Europe", "summer_school")
    return Page(HOME, "DML — Data ML School", clean_space(BeautifulSoup(html, "html.parser").get_text(" ")),
                html, src, TODAY)


def test_official_annual_directory_and_registration_use_existing_budget():
    listing = school('<a href="/info">Funding</a>' + YEAR + ENROL + ENROL + COURSE)
    assert candidate_links(listing, limit=2) == [HOME + "2027", HOME + "2027/register"]
    assert not candidate_links(replace(listing, source=replace(listing.source, follow_links=False)))
    assert not candidate_links(school(YEAR + ENROL + COURSE), blocked_domains=["example.edu"])


@pytest.mark.parametrize("html", [
    YEAR + ENROL + "10–12 August 2026", YEAR + ENROL + "2027",
    YEAR.replace("DML", "ABC") + COURSE, ENROL.replace("/2027", "/2028") + COURSE,
    ENROL.replace("/2027", "https://unrelated.edu/2027") + COURSE,
    '<div hidden>' + YEAR + ENROL + '</div>' + COURSE,
])
def test_annual_link_requires_visible_same_site_route_and_matching_year(html):
    assert not candidate_links(school(html))


def test_administrative_application_links_do_not_consume_school_budget():
    links = ["Visa Application Centre", "My Event Applications", "My Funding Applications",
             "Funding Database", "Summer School on Funding Databases"]
    assert candidate_links(school("".join(f'<a href="/{i}">{t}</a>' for i, t in enumerate(links)))) == [HOME + "4"]


ROOT = HOME + "science-reu/"
APPLY, DETAILS = ROOT + "application", ROOT + "program-details"
ROOT_BODY = (
    "<h2>2027 Research Experience for Undergraduates</h2>May 24 - July 30, 2027. "
    "Undergraduate students are paired up with faculty to do research at Example University. "
    "Applications are now open for Summer 2027."
)
CALL = "Applications are now open for Summer 2027. Application deadline: February 3, 2027."
REQUIREMENTS = "All student participants in the Science REU Program must: Have completed one year of college."
DETAIL_BODY = (f"Eligibility {REQUIREMENTS} Application Materials "
               "The application deadline for enrollment in the Summer 2027 REU program is February 3, 2027.")


def calls(body=ROOT_BODY, call=CALL, details=DETAIL_BODY):
    src = Source("Science REU", ROOT, "1", "North America", "research_training_provider",
                 follow_links=False, programme_key="science", evidence_urls={"application": APPLY, "programme": DETAILS})
    nav = f'<nav><a href="{ROOT}">Home</a><a href="{APPLY}">Application</a><a href="{DETAILS}">Details</a></nav>'
    pages = []
    for url, title, text in ((ROOT, "Science REU Program", body), (APPLY, "Application", call),
                             (DETAILS, "Program Details", details)):
        html = nav + f"<main>{text}</main>"
        content = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
        pages.append(Page(url, title, content, html, src, TODAY))
    return pages


def test_paired_reu_evidence_keeps_provenance_and_does_not_supply_attendance():
    with evaluation_date(TODAY):
        record, = extract_with_programme_evidence(calls(), {})
        assert record.deadline == date(2027, 2, 3)
        assert record.eligibility == REQUIREMENTS
        assert record.evidence_sources["deadline"] == record.application_link == APPLY
        assert record.evidence_sources["eligibility"] == DETAILS
        assert record.evidence_sources["duration_evidence"] == ROOT
        assert record.mode == "uncertain" and not public_tier(apply_hard_filters(record, {}))
        assert not extract_with_programme_evidence(calls(body=ROOT_BODY.replace("do research", "attend classes")), {})
        negated = ROOT_BODY.replace("Undergraduate students", "Not all undergraduate students")
        assert not extract_with_programme_evidence(calls(body=negated), {})


@pytest.mark.parametrize("failure", ["stale", "unlinked", "closed", "duplicate", "missing", "wrong-year", "mismatch"])
def test_unverified_or_conflicting_corroboration_does_not_complete_application(failure):
    pages = calls()
    if failure == "closed":
        pages = calls(call=CALL + " Applications closed.")
    elif failure == "duplicate":
        pages = calls(call=CALL + " Apply by February 8.")
    elif failure == "wrong-year":
        pages = calls(details=DETAIL_BODY.replace("2027", "2026"))
    elif failure == "mismatch":
        pages = calls(details=DETAIL_BODY.replace("February 3", "February 4"))
    elif failure == "unlinked":
        pages[1].html = pages[1].html.replace(DETAILS, "/other")
    elif failure == "missing":
        pages.pop()
    else:
        pages[1].stale_if_error = True
    with evaluation_date(TODAY):
        record, = extract_with_programme_evidence(pages, {})
        assert not record.deadline and record.source_conflicts
