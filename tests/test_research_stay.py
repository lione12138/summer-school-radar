"""The first/last permitted visit dates are not the participant's duration."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.programme_catalog import _edition_record
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_components import duration_label, duration_label_zh
from research_school_radar.site_programme import _programme_pattern
from research_school_radar.site_public_api import public_api_payload
from research_school_radar.utils import clean_space, load_yaml


PROFILE = load_yaml(Path("config/profile.yaml"))
TODAY = date(2026, 12, 28)
HOME = "https://materials.example.edu/internship/"
APPLY = HOME + "apply/"
GUIDE = """<h2>URI application process</h2> APPLICATIONS ARE OPEN UNTIL JANUARY 20, 2027
Applications for the Undergraduate Summer Research Internship program are open until January 20, 2027, midnight CET.
Select three undergraduate research projects that are being offered for the summer of 2027.
The University of Lakes will match each student with a research group in June.
<a href="https://apply.example.edu/form">Click here to submit your application</a>"""
DETAILS = """<h2>Summer Internships for Undergraduates 2027</h2>
Applications are open until January 20, 2027! The Lakes Center for Materials hosts undergraduate students.
Students taking part in the program spend 8 to 11 weeks working in a laboratory of the Lakes Center for Materials
at the University of Lakes, where they have the opportunity to work on a research project and present findings.
Financial support The host research group covers the costs of housing for the whole period of the research stay
and reimburses travel costs to Switzerland for the selected applicant.
Housing for all students is arranged directly by the Lakes Center for Materials.
Local living expenses (such as meals and local transportation) are not covered by the host.
All students must have their own health and accident insurance throughout the stay.
Insurance costs are not reimbursed by the host.
The cost of meals at the cafeteria is CHF 30 per day; local transport costs between CHF 40 and CHF 50.
Research stays last at least 8 weeks and have a maximum duration of 11 weeks in the period from June 15 to August 31, 2027.
However, the minimum duration depends on the specific projects offered each year.
To apply to the program, you need to fulfill the following conditions: Be a full-time undergraduate student.
Attend the poster session on August 18, 2027. Master's students are unfortunately not eligible to apply."""


def _pages(guide=GUIDE, details=DETAILS):
    source = Source("University of Lakes Undergraduate Summer Research Internship", APPLY, "1", "Europe",
                    "research_training_provider", programme_key="lakes-stay", health_id="lakes-stay",
                    evidence_urls={"programme": HOME}, follow_links=False)
    linked = replace(source, url=HOME, registry_id=APPLY, health_id="", notes="Linked from " + APPLY, follow_links=True)
    pages = []
    for owner, body, target in ((source, guide, HOME), (linked, details, APPLY)):
        html = f'<nav><a href="{target}">Summer Internships</a></nav><main>{body}</main>'
        text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
        pages.append(Page(owner.url, "Undergraduate Summer Research Internship", text, html, owner, TODAY))
    return pages


def test_stay_duration_and_benefit_boundaries_survive_snapshot_and_public_projections():
    pages = _pages()
    with evaluation_date(TODAY):
        skips = {}
        records = extract_with_programme_evidence(pages, PROFILE, skips)
        assert not skips
        original, = records
        row = apply_hard_filters(candidate_from_mapping(candidate_to_dict(original)), PROFILE)
        assert row.identity_key == "lakes-stay:2027" and public_tier(row) == "funded"
        assert row.start_date is row.end_date is None and not row.sessions
        assert row.duration_days == 56 and row.deadline == date(2027, 1, 20)
        assert duration_label(row) == "8–11 weeks" and duration_label_zh(row) == "8–11 周"
        assert not row.fee and row.fee_eur is None
        assert financial_terms(row).meals == "not_covered"
        assert "Housing covered" in row.financial_summary and "保险自理" in financial_summary_zh(row)
        api, = public_api_payload([row])["opportunities"]
        edition = _edition_record(row)
        for entry in (api, edition):
            assert (entry["duration_min_days"], entry["duration_max_days"]) == (56, 77)
        assert "56–77 days" in _programme_pattern([edition])["duration"]
        assert "duration_max_days" not in _edition_record(replace(row, duration_days=70))
        packet = build_evidence_packet(row, pages, [], RecordAuditConfig())
        for field in ("duration_evidence", "deadline_evidence", "funding_evidence", "funding_scope", "eligibility"):
            url = APPLY if field == "deadline_evidence" else HOME
            assert row.evidence_sources[field] == url
            assert any(getattr(row, field) in s["text"] and s["source_url"] == url for s in packet)


@pytest.mark.parametrize("details", [
    DETAILS.replace("January 20", "January 21"),
    DETAILS.replace("8 to 11", "9 to 11"),
    DETAILS.replace("June 15", "June 28"),
    DETAILS.replace("August 18", "September 18"),
    DETAILS.replace("2027", "2026"),
    DETAILS.replace("Financial support", "No financial support"),
    DETAILS + " Tuition is CHF 200.",
    DETAILS + " The stay has been cancelled.",
    DETAILS + " Some housing is not guaranteed.",
])
def test_conflicting_stay_details_do_not_rescue_an_undated_form(details):
    with evaluation_date(TODAY):
        assert not extract_with_programme_evidence(_pages(details=details), PROFILE)


def test_document_set_must_be_unique_current_and_owned_by_the_registered_call():
    root, details = _pages()
    with evaluation_date(TODAY):
        for docs in ([root], [root, details, details], [root, replace(details, stale_if_error=True)],
                     [root, replace(details, source=replace(details.source, registry_id=HOME))],
                     _pages(guide=GUIDE.replace("https://apply.example.edu/form", "javascript:void(0)"))):
            assert not extract_with_programme_evidence(docs, PROFILE)
