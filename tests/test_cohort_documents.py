from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.cohort_documents import linked_intake
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 28)
BASE = "https://www.example.edu/river"
ROLES = {"application": BASE + "/apply", "programme": BASE + "/faq"}
HOME = """<h1>STAR Program</h1>2026 STAR Student Cohort
The Summer Undergraduate Research Training (STAR) Program provides biomedical summer research projects for undergraduates.
The official dates for the next STAR Program cohort are June 7 through Aug. 6, 2027.
Designated housing near Hills University The STAR program application for Summer 2027 is now open.
The application deadline is Jan. 22. <a href="https://admit.example.edu/">Apply Today</a>
A compensation package of approximately $5,000 for nine weeks. Your offer will be all salary or a combination of salary and allocation for housing or travel.
Training is offered at the Lakes Medical Center."""
CALL = """<h1>STAR Admissions</h1>We only accept students attending college in the U.S.
The application for the 2026 cohort is now closed.
Applications, unofficial transcripts and letters of recommendation are due electronically by 8 a.m. (Central Time) Friday, Jan. 22, 2027.
Applications are considered complete once we receive your two letters of recommendation on or before 8 a.m. (Central Time) Friday, Jan. 22, 2027."""
FAQ = """<h1>STAR Program Frequently Asked Questions</h1>
All applicants must currently be attending a university in the United States and returning to complete their undergraduate degree.
Applicants must have a minimum GPA of 3.0. Those who graduate before or during the program cannot participate.
First-year applicants need previous research experience or a science fair award.
Only international students who are employable and enrolled in educational programs in the United States are eligible to apply.
Participants are compensated approximately $5,000 (before taxes) for nine weeks.
The compensation may be all salary or a mixture of salary, housing, transportation allowance depending on funding source.
Travel and housing reimbursements vary depending on grant sources. Housing typically costs about $2,000 for the full period.
Students may reside in the Greater River area and can reliably commute to the Lakes Medical Center.
Hills University provides housing. We require STAR participants to be on site for nine weeks.
Can I apply after Jan. 22, 2027? No, submit all documents (including letters of recommendation) by 8 a.m. on Friday, Jan. 22, 2027.
You will be matched according to mentor availability, funding, and your research interest.
We will notify you prior to the start of the program regarding your lab assignment."""


def pages(change=None):
    urls = [BASE, *ROLES.values()]
    links = "".join(f'<a href="{u}">Go to programme</a>' for u in urls)
    result = []
    for n, body in enumerate([HOME, CALL, FAQ]):
        html = f"<nav>{links}</nav><main>{body}</main>"
        if change and n == change[0]:
            assert change[1] in html
            html = html.replace(change[1], change[2], 1)
        source = Source("University", urls[n], "1", "North America", "research_training_provider",
                        programme_key="star", evidence_urls=ROLES, follow_links=False)
        soup = BeautifulSoup(html, "html.parser")
        result.append(Page(urls[n], soup.h1.get_text(), clean_space(soup.get_text(" ")), html, source, DAY))
    return result


def test_cohort_documents_agree_and_keep_field_level_citations():
    docs = pages()
    with evaluation_date(DAY):
        skips = {}
        row, = extract_with_programme_evidence(docs, {}, skips)
        assert skips == {}
        row = apply_hard_filters(row, {})
        assert public_tier(row) == "funded"
    assert row.identity_key == "star:2027" and row.deadline == date(2027, 1, 22)
    assert row.deadline_evidence in docs[1].text and "Central Time" in row.deadline_evidence
    assert row.mode_evidence in docs[2].text and row.duration_evidence in docs[0].text
    assert row.evidence_sources["deadline"] == ROLES["application"]
    assert row.evidence_sources["mode"] == row.evidence_sources["eligibility"] == ROLES["programme"]
    assert "minimum GPA" in row.eligibility and "international students" in row.eligibility
    assert "research projects for undergraduates" in row.summary and row.summary in docs[0].text
    assert row.evidence_sources["summary"] == BASE and "mixture of salary" in row.funding_evidence
    assert "税前总报酬约 $5,000" in financial_summary_zh(row) and "住宿约 $2,000" in financial_summary_zh(row)
    assert "before taxes" in row.funding_evidence and "Housing typically costs" in row.funding_evidence
    assert financial_terms(row).travel_support != "covered" and financial_terms(row).accommodation != "covered"
    assert financial_terms(row).support_status == "offered"
    limited = replace(row, funding_scope=row.funding_scope + " Funding is not guaranteed.")
    assert financial_terms(limited).support_status == "conditional"


@pytest.mark.parametrize("change", [
    (0, "Jan. 22", "Jan. 23"), (1, "2026 cohort", "2027 cohort"), (1, "Friday", "Tuesday"),
    (0, "Jan. 22.", "Jan. 22. The application deadline is Feb. 15."),
    (0, "Training is offered", "Applications are not open. Training is offered"),
    (1, "Admissions</h1>", "Admissions</h1>Updated 2027-01-23."),
    (2, "full period.", "full period if funds permit."),
    (1, "on or before 8", "on or before 9"), (1, "Jan. 22", "Jan. 25"),
    (2, "Jan. 22", "Jan. 23"), (2, "on site", "online"),
    (2, "mentor availability", "capacity"), (2, "minimum GPA", "minimum score"),
    (2, "$5,000", "$7,000"), (2, "STAR Program", "UNKNOWN Program"),
    (0, "admit.example.edu", "admit.example.edu.invalid"), (1, BASE + "/faq", BASE + "/previous-faq"),
    (2, '<a href=', '<a hidden href='), (2, "for nine weeks", "for ten weeks"),
])
def test_document_disagreement_is_not_patched_from_one_source(change):
    assert not linked_intake(*pages(change), {})


def test_ambiguous_missing_or_stale_documents_never_qualify():
    home, admissions, faq = pages()
    assert not linked_intake(home, admissions, replace(faq, stale_if_error=True), {})
    assert not linked_intake(home, replace(admissions, url="https://other.edu/apply"), faq, {})
    assert not linked_intake(replace(home, source=replace(home.source, layer="discovery")), admissions, faq, {})
    assert not extract_with_programme_evidence([home, admissions], {})
    assert not extract_with_programme_evidence([home, admissions, faq, faq], {})
