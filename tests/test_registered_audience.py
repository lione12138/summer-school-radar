from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.applicant_evidence import SCOPE, attach_applicant_conditions
from research_school_radar.extract import sample_candidate
from research_school_radar.models import Page, Source
from research_school_radar.registered_audience import registered_audience, us_status_or_study
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import html_to_text


HOME = "https://research.example.edu/summer"
TITLE = "Summer Research Experience for Undergraduates"
PERIOD = "June 14 - August 13, 2027"
DEADLINE = "Application deadline: Friday, February 12, 2027"
DATES = f"<p>{PERIOD}</p><p>{DEADLINE}</p>"
AUDIENCE = ("<h2>Participation requirements:</h2><ul>"
            "<li>You must be a US Citizen or Permanent Resident (Green Card)</li>"
            "<li>You must be 18 years of age or older by the start of the program.</li></ul>")


@pytest.fixture
def row():
    with evaluation_date(date(2026, 12, 29)):
        return replace(sample_candidate({}), title=TITLE, source_url=HOME, programme_key="student-research",
                       source_layer="1", start_date=date(2027, 6, 14), end_date=date(2027, 8, 13),
                       deadline=date(2027, 2, 12), deadline_evidence=DEADLINE, duration_evidence=PERIOD,
                       eligibility="")


def page(body, heading=f"<h1>{TITLE}</h1>"):
    html = f"<main>{heading}{DATES}{body}</main>"
    source = Source("Example", HOME, "1", "US", "research_training_provider",
                    programme_key="student-research", health_id="student-research")
    return Page(HOME, TITLE, html_to_text(html), html, source, date(2026, 12, 29))


def test_keeps_all_list_items_and_stops_before_materials(row):
    call = page(AUDIENCE + "<hr><h2>Application Materials</h2><p>Submit a CV.</p>")
    assert registered_audience(call, row) == ("You must be a US Citizen or Permanent Resident (Green Card) "
                                               "You must be 18 years of age or older by the start of the program.")
    assert not row.eligibility


@pytest.mark.parametrize("wrapper", ["{}", "<div>{}</div>"])
def test_keeps_all_exception_paragraphs_and_does_not_truncate(wrapper, row):
    block = ("<ul><li>Current and incoming graduate students enrolled in U.S. institutions.</li>"
             "<li>Priority may be given to U.S. citizens.</li></ul>"
             "<p>F-1 and other international students must have appropriate work authorization. "
             + "Consult the international office. " * 26 + "Approval is required before arrival.</p>")
    call = page("<h2>Who should apply?</h2>" + wrapper.format(block) + "<h2>How to apply</h2>")
    actual = registered_audience(call, row)
    assert actual == html_to_text(block) and len(actual) > 1000


def test_limits_sibling_programmes_and_rechecks_the_actual_cutoff(row):
    text = ("No strict GPA requirement. You must not have completed your degree before the program begins. "
            "Due to NSF funding requirements, our program is open only to U.S. citizens or permanent residents.")
    call = page(f"<p>{text}</p><h3>Academic-Year Internship</h3><p>Application deadline: October 31, 2026</p>"
                "<h4>Eligibility</h4><p>Applicants must be enrolled at a local college.</p>", f"<h3>{TITLE}</h3>")
    item = replace(row, deadline_evidence=DEADLINE + " (other dates listed: 2026-10-31)")
    assert registered_audience(call, item) == text
    assert registered_audience(call, replace(item, deadline=date(2026, 10, 31))) == ""


def test_adjacent_citizenship_clarification_retained(row):
    block = ("<p>This school is open to science students who have completed at least one year of graduate work.</p>"
             "<p>Both US citizens and non-US citizens are eligible to apply (citizenship is not a requirement).</p>")
    assert registered_audience(page(block + "<p>Housing provided.</p>"), row) == html_to_text(block)


def test_secondary_funding_footnote_is_not_an_admission_exception(row):
    body = ("<h2>Who can apply?</h2><h3>Eligibility criteria</h3><p>Students must fulfil the following:</p>"
            "<ul><li>be at least 18 years old.</li><li>be a national of Canada* ;</li>"
            "<li>be enrolled for the academic year 2026-27;</li></ul>")
    grant = ("<h2>Sponsorship</h2><p>*Canadian students enrolled in a Canadian institution may apply for "
             "additional support from the national agency.</p>")
    assert registered_audience(page(body + grant), row).endswith("academic year 2026-27;")
    assert not registered_audience(page(body), row)
    assert not registered_audience(page(body + grant.replace("additional support from", "an exception from")), row)


@pytest.mark.parametrize("body", [
    AUDIENCE + AUDIENCE,
    AUDIENCE + "<h2>Questions</h2><p>International students are also eligible.</p>",
    "<h2>Other programme</h2>" + AUDIENCE,
    "<h1>Field Course</h1>" + AUDIENCE,
    "<h2>Scholarships</h2>" + AUDIENCE,
    "<p>NSF-funded applicants must be U.S. citizens or permanent residents.</p>",
    "<h2>Summer 2026</h2>" + AUDIENCE,
    "<aside>" + AUDIENCE + "</aside>",
    "<div hidden>" + AUDIENCE + "</div>",
    "<p>Currently, participants must be citizens or permanent residents of the U.S.</p>" * 2,
    AUDIENCE.replace("You must be 18", "In 2026 you must be 18"),
    AUDIENCE + "<h2>Second call</h2><p>July 1 - August 2, 2027</p>",
    AUDIENCE + "<h2>Second call</h2><p>Application deadline: February 14, 2027</p>",
    "<h2>Eligibility</h2><p>Check the eligibility rules on the application portal.</p>",
])
def test_ambiguous_stale_hidden_and_partial_claims_are_rejected(row, body):
    assert not registered_audience(page(body), row)


def test_edition_and_literal_quote_must_agree_with_scanner_text(row):
    call = page(AUDIENCE)
    assert not registered_audience(replace(call, text=call.text.replace("US Citizen", "UK Citizen")), row)
    assert not registered_audience(replace(call, text=call.text.replace(DEADLINE, "")), row)
    assert not registered_audience(replace(call, stale_if_error=True), row)
    assert not registered_audience(call, replace(row, title=TITLE + " 2026"))
    assert not registered_audience(call, replace(row, start_date=date(2027, 6, 15)))
    assert not registered_audience(call, replace(row, source_url=HOME + "/other"))


INTRO = "This program is open to undergraduate students studying chemistry."
ROUTES = ("In order to be elligible for this program, studetns must either be a current US "
          "citizen/permanent resident, or must be studying at a US-based institution.")
PARAGRAPH = f"<p><strong>Eligibility</strong></p><p>{INTRO} {ROUTES}</p>"


def test_an_alternative_admission_path_is_a_literal_continuation(row):
    row = replace(row, eligibility=INTRO, evidence_sources={"eligibility": HOME})
    call = page(PARAGRAPH + "<p><strong>Benefits</strong></p><p>A housing allowance.</p>")
    assert registered_audience(call, row, supplement=True) == ROUTES
    assert us_status_or_study(ROUTES)
    assert us_status_or_study("Applicants must either be a U.S. citizen or permanent resident "
                              "or be studying at a U.S.-based university.")
    assert not us_status_or_study("For a grant, " + ROUTES)
    assert not us_status_or_study(ROUTES.replace("or must", "and must"))
    assert not us_status_or_study(ROUTES + " Waivers are available.")
    assert not registered_audience(call, replace(row, evidence_sources={}), supplement=True)
    assert not registered_audience(call, replace(row, eligibility=INTRO[:-1]), supplement=True)
    assert not registered_audience(replace(call, text=call.text.replace(INTRO, "")), row, supplement=True)
    funded = INTRO.replace("program", "scholarship program")
    assert not registered_audience(page(PARAGRAPH.replace(INTRO, funded)),
                                   replace(row, eligibility=funded), supplement=True)
    assert row.eligibility == INTRO


def test_alternative_route_remains_separate_from_the_primary_audience(row):
    call = page(PARAGRAPH)
    call = replace(call, source=replace(call.source, follow_links=False))
    row = replace(row, eligibility=INTRO, evidence_sources={"eligibility": HOME}, eligibility_zh="",
                  registry_id=call.source.source_id, deadline_status="open")
    attach_applicant_conditions(row, [call])
    assert row.eligibility == INTRO and row.evidence_sources["eligibility"] == HOME
    assert row.evidence_excerpts[SCOPE] == ROUTES and row.evidence_sources[SCOPE] == HOME
    missing = replace(row, evidence_excerpts={}, evidence_sources={"eligibility": HOME})
    attach_applicant_conditions(missing, [replace(call, stale_if_error=True)])
    assert SCOPE not in missing.evidence_excerpts


@pytest.mark.parametrize("block", [
    PARAGRAPH.replace("Eligibility", "Scholarship eligibility"),
    PARAGRAPH.replace("students studying", "students currently studying"),
    PARAGRAPH.replace(" In order", "</p><p>In order"),
    PARAGRAPH.replace("US-based", "non-US"),
    PARAGRAPH + "<p>Waivers are possible.</p>",
    PARAGRAPH + "<h2>Exceptions</h2><p>International students may also apply.</p>",
    PARAGRAPH + "<h3>Who can apply?</h3>",
    "<h2>2026 Intake</h2>" + PARAGRAPH,
    "<div hidden>" + PARAGRAPH + "</div>",
    PARAGRAPH + "<h2>Another call</h2><p>Application deadline: February 17, 2027</p>",
])
def test_alternative_path_cannot_be_detached_from_its_eligibility_block(row, block):
    row = replace(row, eligibility=INTRO, evidence_sources={"eligibility": HOME})
    assert not registered_audience(page(block), row, supplement=True)
