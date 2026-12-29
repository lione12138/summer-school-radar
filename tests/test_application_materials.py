from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.application_requirements import requirements
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.extract import extract_candidate
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_evidence import _official_evidence
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 29)
TITLE = "Applied Statistics Summer School 2027"
URL = "https://school.example.edu/summer"
SCHEDULE = (
    f"<h1>{TITLE}</h1><p>June 14–25, 2027, Berlin, Germany. "
    "Application deadline: March 1, 2027. This is an in-person summer school.</p>"
)
CHECKLIST = "<h2>Required documents</h2><ul><li>CV (max 2 pages)</li><li>Two letters of recommendation</li></ul>"


def page(body, *, schedule=SCHEDULE, **source_fields):
    source = Source("University", URL, "1", "Europe", "research_training_provider",
                    programme_key="summer", health_id="summer", follow_links=False)
    html = f"<main>{schedule}{body}</main>"
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(URL, TITLE, text, html, replace(source, **source_fields), DAY)


def extract(record):
    with evaluation_date(DAY):
        return extract_candidate(record, {})


def test_literal_quote_round_trip_and_distinct_letter_count():
    record = page(CHECKLIST)
    with evaluation_date(DAY):
        row, = extract_with_programme_evidence([record], {})
    quote = row.evidence_excerpts["application_materials"]
    assert quote == "Required documents CV (max 2 pages) Two letters of recommendation"
    assert quote in record.text
    assert row.evidence_sources["application_materials"] == URL
    assert row.programme_key == "summer"
    restored = candidate_from_mapping(candidate_to_dict(row))
    result = requirements(restored, _official_evidence(restored), URL)
    assert [x["zh"] for x in result] == ["简历（不超过 2 页）", "2 封推荐信"]
    assert all(x["url"] == URL for x in result)


@pytest.mark.parametrize("body", [
    "<p>Applicants are required to submit a motivation letter, CV, and reference letter.</p>",
    "<p>The program application requirements include a personal history statement and an unofficial transcript.</p>",
    "<p>Please upload the following documents:</p><ul><li>CV</li><li>Academic transcript</li></ul>",
])
def test_explicit_submission_statements(body):
    record = page(body)
    quote = extract(record).evidence_excerpts["application_materials"]
    assert quote in record.text
    assert "Application deadline" not in quote


def test_identity_document_condition_remains_in_original_only():
    record = page("<h2>Required Documents</h2>"
                  "<ul><li>Identity Document (*PASSPORT in case you are a foreign student*)</li>"
                  "<li>Enrolment Form</li><li>Curriculum Vitae</li></ul>")
    row = replace(extract(record), programme_key="summer")
    assert "PASSPORT in case you are a foreign student" in row.evidence_excerpts["application_materials"]
    note, = requirements(row, _official_evidence(row), URL)
    assert note["zh"] == "报名表 · 简历"


def test_required_list_retains_every_clause_across_semicolons():
    body = ("<p>Applications will require a personal statement; a research statement; a copy of your transcript; "
            "a recent CV; and two letters of recommendation.</p>")
    with evaluation_date(DAY):
        school, = extract_with_programme_evidence([page(body)], {})
    notes = requirements(school, _official_evidence(school), URL)
    assert [x["zh"] for x in notes] == ["个人陈述 · 研究陈述 · 成绩单 · 简历", "2 封推荐信"]


@pytest.mark.parametrize("body", [
    "<p>Applicants may optionally submit a CV.</p>",
    "<h2>Scholarship application</h2>" + CHECKLIST,
    "<h2>After admission</h2><p>Please submit your transcript.</p>",
    "<h2>Application requirements 2026</h2>" + CHECKLIST,
    "<h2>2026</h2>" + CHECKLIST,
    "<h2>Track A</h2>" + CHECKLIST,
    "<p>Two separate cohorts are available.</p>" + CHECKLIST,
    "<p>Do not submit a CV.</p>",
    "<p>Please submit a CV if applying for a grant.</p>",
    "<p>Please submit a CV in case you are a foreign student.</p>",
    "<p>Please submit a CV to Example Person.</p>",
    "<p>Please submit a CV to someone@example.edu.</p>",
    "<p>Please submit a CV. Phone 123456789.</p>",
    "<p>Please submit a CV at https://example.edu/start.</p>",
    "<p>Please submit a CV.</p><p>Please submit two recommendation letters.</p>",
    "<aside>" + CHECKLIST + "</aside>",
    "<div hidden>" + CHECKLIST + "</div>",
    "<form>" + CHECKLIST + "</form>",
    "<footer>" + CHECKLIST + "</footer>",
    "<p>Please submit a CV, " + "a transcript, " * 32 + "and a letter of recommendation.</p>",
])
def test_ignore_unrelated_private_or_ambiguous_blocks(body):
    row = extract(page(body))
    assert not row or "application_materials" not in row.evidence_excerpts


@pytest.mark.parametrize("record", [
    replace(page(CHECKLIST), stale_if_error=True),
    replace(page(CHECKLIST), url=URL + "/another"),
    replace(page(CHECKLIST), fetched_at=date(2027, 3, 2)),
    page(CHECKLIST, layer="discovery"),
    page(CHECKLIST, layer="2"),
    page(CHECKLIST, programme_key=""),
    page(CHECKLIST, health_id=""),
    page(CHECKLIST, follow_links=True),
    page(CHECKLIST, evidence_urls={"application": URL + "/form"}),
    page(CHECKLIST, schedule=SCHEDULE + "<p>Application deadline: February 12, 2027.</p>"),
    page(CHECKLIST, schedule=SCHEDULE + "<p>July 2–15, 2027</p>"),
    replace(page(CHECKLIST), text=page(CHECKLIST).text.replace("CV (max 2 pages)", "Official transcript")),
])
def test_require_one_fresh_registered_edition(record):
    row = extract(record)
    assert not row or "application_materials" not in row.evidence_excerpts
