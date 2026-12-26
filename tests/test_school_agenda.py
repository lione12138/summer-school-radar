from datetime import date
from dataclasses import replace

import pytest

from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.school_agenda import residential_agenda
from research_school_radar.summer_call_adapters import iaifi_school


TODAY = date(2026, 12, 26)
SITE = "https://school.edu/winter/"
DATES = "August 2–5, 2027"
LINK = "https://forms.example.edu/form/abcdefghijklmn"
FUNDING = ("Costs of dorm accommodations will be reimbursed by QRI, contingent upon attendance. "
           "Students for the Winter School are expected to cover the cost of travel.")
HTML = f"""
<main><h1>QRI Winter School</h1><article><h1>Winter School 2027</h1>
<ul><li>{DATES}</li><li>Wellington, NZ</li></ul>
<h2>About</h2><p>The Institute of Physics Research (QRI) teaches physics.
The Winter School will include lectures in statistical physics.
Hands-on tutorials provide students with practical training in numerical methods.</p>
<h2>Apply</h2><p><a href="{LINK}">Apply by February 8, 2027</a></p>
<h2>Costs</h2><ul><li>There is no registration fee for the Winter School. {FUNDING}</li>
<li>The Winter Workshop includes a separate stay at your own expense.</li></ul>
<h2>Agenda</h2><h3>Monday, August 2, 2027</h3><h3>Tuesday, August 3, 2027</h3>
<h3>Wednesday, August 4, 2027</h3><h3>Thursday, August 5, 2027</h3>
<h2>FAQ</h2>Will there be an option for virtual attendance?
Applications for virtual attendance are now closed.</article></main>"""


def page(html):
    source = Source("Search result", SITE, "discovery", "global", "search_result")
    return prepare_discovery_page(Page(SITE, "", "", html, source, TODAY))


def test_date_and_place_need_the_teaching_schedule_and_residential_terms():
    call = page(HTML)
    with evaluation_date(TODAY):
        record = apply_hard_filters(extract_candidate(call, {}, as_of=TODAY), {})
        assert not record.failed_hard_conditions and not public_tier(record)
        assert record.deadline == date(2027, 2, 8) and record.deadline_status == "open"
    assert record.duration_days == 4 and record.location == "Wellington, NZ"
    assert record.mode == "in-person" and record.mode_evidence in call.text
    assert record.fee_eur == 0 and record.funding_evidence == FUNDING
    assert record.funding_type == ["accommodation"] and record.funding_scope == FUNDING
    assert record.organizer == "Institute of Physics Research (QRI)"
    assert record.summary.startswith("The Winter School will include lectures")
    assert record.application_link == SITE
    assert not residential_agenda(replace(call, stale_if_error=True))


def test_registered_and_discovered_calls_share_facts_but_only_registered_forms_are_published_directly():
    html = (HTML.replace("QRI", "IAIFI").replace("Winter", "Summer")
            .replace("Wellington, NZ", "Boston/Cambridge, MA")
            .replace(LINK, "https://app.smartsheet.com/b/form/12345abc")
            .replace("<li>The Summer Workshop", "<li>Lunch each day will be provided during the Summer School.</li>"
                      "<li>The Summer Workshop"))
    url = "https://iaifi.org/phd-summer-school"
    source = Source("IAIFI Summer School", url, "1.5", "North America", "research_training_provider",
                    programme_key="iaifi-summer-school")
    discovery = replace(page(html), url=url + ".html")
    registered = replace(discovery, source=source, url=url)
    school = extract_candidate(registered, {}, as_of=TODAY)
    found = extract_candidate(discovery, {}, as_of=TODAY)
    assert school.application_link == "https://app.smartsheet.com/b/form/12345abc"
    assert found.application_link == discovery.url
    assert school.mode == found.mode == "in-person"
    assert school.funding_evidence == found.funding_evidence and school.funding_evidence in registered.text
    assert "Lunch each day" in school.funding_evidence and "Workshop" not in school.funding_evidence
    assert financial_terms(school).travel_support == "not_covered"
    for altered in (html.replace("app.smartsheet.com", "other.example.edu"), html.replace("Thursday", "Monday")):
        assert not iaifi_school(replace(registered, html=altered))


@pytest.mark.parametrize("old,new", [
    ("Thursday", "Friday"), ("August 3,", "August 4,"), ("School 2027", "School 2026"),
    ("Wellington, NZ", "TBA"), ("Wellington, NZ", "Online, NZ"), ("<ul>", "<ul hidden>"),
    ("virtual attendance are now closed", "virtual attendance are open"),
    ("<a href", "<a style='display:none' href"), (LINK, "javascript:void(0)"),
    ("<a href", "<a aria-disabled='true' href"), ("<h2>Apply", "<h2>Workshop registrations"),
    ("<h2>Agenda", "<h2>Workshop schedule"), ("<ul>", "<h2>Workshop dates</h2><ul>"),
    ("Apply by", "Workshop apply by"), ("Apply by", "Registration closes"),
    ("reimbursed by QRI", "reimbursed by ABC"), ("Winter School. Costs", "Winter Workshop. Costs"),
    ("contingent upon attendance", "only for selected students"), ("no registration fee", "a registration fee"),
    ("<h2>FAQ", "Course fee: USD 950. <h2>FAQ"), ("<h2>FAQ", "Apply by March 7, 2027. <h2>FAQ"),
    ("<h2>FAQ", "All classes are remote. <h2>FAQ"), ("<li>There", "<li hidden>There"),
])
def test_conflicting_or_incomplete_cards_provide_no_new_evidence(old, new):
    call = page(HTML.replace(old, new, 1))
    assert not residential_agenda(call)
