from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.ai_home import merge_ai_for_homepage
from research_school_radar.application_brief import application_brief
from research_school_radar.evidence import verified_eligibility_parts
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.stipend_terms import stipend_terms
from research_school_radar.utils import clean_space


TODAY = date(2028, 1, 2)
JOINT = """
<main><h1>Summer Research Initiative</h1>
<p>The Summer 2028 Social Sciences SRI is an eight week, on-campus experience at the University of Example, Lakeside.
The course is open to undergraduate students enrolled in colleges in the United States and the United States territories.</p>
<p>The 2028 program dates are June 1, 2028 - July 23, 2028. Participants must arrive on May 29th for orientation.</p>
<ul><li>Be citizens or permanent residents of the United States;</li>
<li>Be enrolled full-time at an accredited four-year higher education institution;</li>
<li>Demonstrate an interest in future doctoral study.</li></ul>
<p>Participants are required to reside in campus housing and work on research projects, meeting with mentors.</p>
<p>Students in the Summer Research Initiative (SRI) will receive a $4,250 stipend (before taxes).
The SRI will cover housing, round trip travel to and from Lakeside.</p>
<p>Application Deadlines</p>
<ul>
<li><strong>February 12, 2028:</strong> The Academic Network (AN) Summer Research Opportunities Program application and transcript.</li>
<li><strong>February 12, 2028:</strong> The University of Example Summer Research Initiative (SRI)
supplemental application.</li>
<li><strong>March 2, 2028:</strong> Deadline for letters of recommendation.</li>
</ul>
<p>You must have submitted both the AN application and the SRI supplemental application.</p>
<a href="https://an.org/apply">AN online application</a>
<a href="/supplement">SRI supplemental application</a></main>
"""
PROPOSAL = """
<nav>Hybrid programs</nav><main><h1>Summer Undergraduate Research Program (SURP)</h1>
<p>This is a faculty-mentored research program for undergraduate students.</p>
<p>SURP scholars will receive a $3,700 stipend, a budget of up to $1,100 for project supplies,
and on-campus housing. Faculty mentors will receive a stipend of $2,100.</p>
<h2>Eligibility</h2><p>Open to full-time, on-the-ground, first year undergraduates in good academic standing.</p>
<p>All students must work with a faculty mentor to design a project proposal for the summer.</p>
<a href="/submit">Submit Your SURP Proposal</a>
<p>The 2028 SURP Program will take place from May 25 to July 1, 2028.
Applications will be accepted until March 2, 2028.</p></main>
"""


def page(html):
    soup = BeautifulSoup(html, "html.parser")
    title = soup.h1.get_text() + " | Example University"
    source = Source(title, "https://example.edu/summer", "1", "North America", "research_training_provider",
                    programme_key="summer", follow_links=False, health_id="summer")
    return Page(source.url, title, clean_space(soup.get_text(" ")), html, source, TODAY)


def test_both_student_submissions_close_before_the_letters():
    root = page(JOINT)
    with evaluation_date(TODAY):
        record, = extract_with_programme_evidence([root], {})
        assert public_tier(apply_hard_filters(record, {})) == "funded"
        assert record.deadline == date(2028, 2, 12) and record.deadline_evidence in root.text
        assert "supplemental application" in record.deadline_evidence and "March 2" in record.deadline_evidence
        assert record.application_link == root.url  # Both steps, not just one form
        assert record.evidence_excerpts["application_link"] in root.text
        assert record.target_level == "undergraduate" and "doctoral study" in record.eligibility
        assert len(verified_eligibility_parts(record, root)) == 2
        assert record.start_date == date(2028, 6, 1) and "May 29th" in record.summary
        assert record.location == "Lakeside" and "permanent residents" in record.eligibility
        assert record.funding_evidence == record.funding_scope and record.funding_scope in root.text
        notes = {r["key"]: r["zh"] for r in application_brief(record)}
        assert "美国公民或永久居民" in notes["access"] and "属地" in notes["access"]
        assert notes["pay"] == "税前津贴 $4,250" and "Lakeside" in notes["travel"]
        assert financial_terms(record).meals == "unknown"
    late = extract_candidate(root, {}, as_of=date(2028, 2, 13))
    assert late.deadline_status == "closed"


def test_ai_cannot_replace_two_verified_steps_with_a_single_supplemental_form():
    root = page(JOINT)
    url = "https://example.edu/supplement"
    field = {"value": url, "evidence_ids": ["E1"], "resolved_evidence_texts": ["Apply at " + url]}
    item = {"page_url": root.url, "validated_confidence": "high", "llm_extraction": {"application_url": field}}
    profile = {"preferred_topics": []}
    with evaluation_date(TODAY):
        record, = extract_with_programme_evidence([root], {})
        shown, = merge_ai_for_homepage([record], [item], profile)
        assert shown.application_link == root.url
        fallback, = merge_ai_for_homepage([replace(record, evidence_excerpts={})], [item], profile)
        assert fallback.application_link == url


@pytest.mark.parametrize(("old", "new"), [
    ("February 12, 2028:", "February 11, 2028:"),
    ("March 2, 2028:", "January 1, 2028:"),
    ("Deadline for letters of recommendation", "Deadline for students"),
    ("submitted both", "submitted either"),
    ('href="/supplement"', 'href="https://example.org/two"'),
    ('href="/supplement"', 'hidden href="/supplement"'),
    ('href="https://an.org/apply"', 'aria-disabled="true" href="https://an.org/apply"'),
    ("https://an.org/apply", "https://an.org.example.com/apply"),
    ("will receive", "may receive"),
    ("will cover", "may cover"),
    ("The SRI will", "The ABC will"),
    ("/supplement\">SRI", "/supplement\">ABC"),
    ("<main>", "<aside>Applications closed</aside><main>"),
    ("</main>", "<p>Housing is not guaranteed.</p></main>"),
    ("on-campus experience", "hybrid experience"),
    ("</main>", "<p>Scholarship application deadline March 17, 2028.</p></main>"),
    ("</main>", "<p>Funding is limited to selected students.</p></main>"),
    ("</main>", "<p>Applications closed.</p></main>"),
])
def test_incomplete_student_call_cannot_fall_back_to_a_funded_listing(old, new):
    root = page(JOINT.replace(old, new, 1))
    with evaluation_date(TODAY):
        record = extract_candidate(root, {})
        assert not record or not public_tier(apply_hard_filters(record, {}))


def test_student_stipend_excludes_the_project_budget_and_mentor_award():
    root = page(PROPOSAL)
    with evaluation_date(TODAY):
        record, = extract_with_programme_evidence([root], {})
        assert record.deadline == date(2028, 3, 2) and record.deadline_evidence in root.text
        assert record.application_link == "https://example.edu/submit"
        assert record.mode == "uncertain" and not public_tier(apply_hard_filters(record, {}))
        assert "$2,100" not in record.funding_evidence
        award = stipend_terms(record)
        assert award.payment == ("$3,700 stipend", "津贴 $3,700")
        assert "budget up to $1,100" in award.en and "上限 $1,100" in award.zh
        assert not stipend_terms(replace(record, funding_scope="Only for some students."))


@pytest.mark.parametrize("text", [PROPOSAL.replace("$3,700 stipend, a", ""), PROPOSAL.replace("will", "may", 1)],
                         ids=["supplies-only", "uncertain-stipend"])
def test_mentor_award_and_supplies_alone_are_not_a_student_stipend(text):
    record = extract_candidate(page(text), {}, as_of=TODAY)
    assert record and record.funding_available is None and not stipend_terms(record)
