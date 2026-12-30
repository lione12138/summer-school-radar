from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.applicant_evidence import attach_applicant_conditions
from research_school_radar.application_brief import application_brief
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.extract import sample_candidate
from research_school_radar.models import Page, Source
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, reviewed_facts
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import html_to_text


TODAY = date(2026, 12, 30)
HOME = "https://university.example.edu/program/"
LINK = HOME + "criteria-and-application-requirements/"
RULES = (
    "<ul><li>U.S. citizens or U.S. permanent residents;</li>"
    "<li>Undergraduate students enrolled in accredited four-year colleges or universities in the United States, "
    "Puerto Rico or other U.S. territories; and</li>"
    "<li>Sophomores, juniors, or non-graduating seniors (who are returning in the fall after SSRP to continue "
    "undergraduate studies).</li><li>A cumulative grade point average of <b>3.2</b> or above; and</li>"
    "<li>An interest in pursuing a PhD (or, in exceptional cases, those interested in the MD/PhD will also be "
    "considered)</li></ul>"
)
BODY = (
    "<p>Eligibility requirements for each funding source is listed below.</p>"
    "<p>All admitted scholars fully participate in the Stanford Summer Research Program, and are expected to "
    "meet all program requirements, regardless of their funding source.</p>"
    f"<p>SSRP-Amgen Scholars Program Eligibility:</p>{RULES}"
    f"<p>Stanford Medicine Dean’s Office Eligibility:</p>{RULES}"
)


@pytest.fixture
def call():
    with evaluation_date(TODAY):
        src = Source("University", HOME, "1", "North America", "research_training_provider", programme_key="school",
                     health_id="school", follow_links=False, evidence_urls={"eligibility": LINK})
        child = replace(src, url=LINK, registry_id=HOME, health_id="")
        row = replace(sample_candidate({}), source_url=HOME, source_layer="1", registry_id=HOME, programme_key="school",
                      eligibility="", eligibility_zh="", evidence_excerpts={}, evidence_sources={},
                      deadline=date(2027, 2, 1), deadline_status="open", start_date=date(2027, 6, 19),
                      end_date=date(2027, 8, 14), duration_evidence="June 19 – August 14, 2027",
                      deadline_evidence="Application Materials Due: February 1, 2027",
                      funding_available=True, funding_evidence="A $4,800 stipend is provided.", funding_scope="")
        main = f'SSRP 2027. {row.duration_evidence}. {row.deadline_evidence}. <a href="{LINK}">Criteria</a>'
        detail = (f'<a href="{HOME}">Program</a>{BODY}'
                  '<p>Students who have already completed their undergraduate work are ineligible for the SSRP.</p>'
                  '<p>Application Requirements and Placement</p><p>Online applications to the Stanford Summer '
                  'Research Program will be accepted until the February 1st application deadline.</p>')
        yield (row, Page(HOME, "Program", html_to_text(main), main, src, TODAY),
               Page(LINK, "Eligibility", html_to_text(detail), detail, child, TODAY))


def test_both_funding_routes_are_audited_together_and_not_a_global_access_rule(call):
    row, root, child = call
    before = reviewed_facts(row)
    attach_applicant_conditions(row, [root, child])
    row = candidate_from_mapping(candidate_to_dict(row))
    assert row.eligibility == html_to_text(BODY) and reviewed_facts(row) != before
    packet = build_evidence_packet(row, [root, child], [], RecordAuditConfig())
    parts = [s["text"] for s in packet if s["kind"] == "eligibility_extract" and s["source_url"] == LINK]
    assert len(parts) == 2 and " ".join(parts) == row.eligibility
    notes = {r["key"]: r for r in application_brief(row)}
    assert "access" not in notes and notes["aid"]["url"] == LINK
    assert "Puerto Rico" in notes["aid"]["en"] and "MD/PhD" in notes["aid"]["zh"]


@pytest.mark.parametrize("old,new", [
    ("3.2", "3.0"), ("MD/PhD", "MD"), ("February 1st", "February 2nd"), (HOME, "/"),
    ("<p>Application", "<h2>2025</h2><p>Application"), ("<ul>", "<p>Some exceptions apply</p><ul>"),
    (RULES, ""), ("<p>Application", "<p>Third Channel Eligibility:</p><p>Application"),
])
def test_reject_changed_or_unlinked_channel(call, old, new):
    row, root, child = call
    html = child.html.replace(old, new, 1)
    attach_applicant_conditions(row, [root, replace(child, html=html, text=html_to_text(html))])
    assert not row.eligibility


def test_reject_stale_and_unverified_pairs(call):
    row, root, child = call
    for a, b in [(replace(root, html="<main>Call</main>"), child), (root, replace(child, stale_if_error=True)),
                 (root, replace(child, fetched_at=date(2026, 12, 29))), (root, replace(child, url="https://evil.test/")),
                 (replace(root, text="2025"), child)]:
        attach_applicant_conditions(row, [a, b])
        assert not row.eligibility
