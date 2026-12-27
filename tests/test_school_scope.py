from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.ai_home import merge_ai_for_homepage
from research_school_radar.extract import extract_candidate, sample_candidate
from research_school_radar.fee_extraction import required_participant_fee
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.programme_scope import research_cohort_evidence
from research_school_radar.provider_content import course_body
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import deterministic_record_issues
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 27)
CALL = """Welcome to the website of European Doctoral Programme in Economic History (ECON).
The 3rd ECON Summer School for doctoral students in economic history, organised as a training event,
will take place in Zagreb, Croatia, from 20 to 24 September 2027.
The Summer School will be hosted by the Historical Institute.
Two calls are now open: a call for applications for doctoral students wishing to attend the Summer School
and a call for workshop proposals from scholars.
Application deadline for both calls: 29 January 2027.
<a href="/students-2027.pdf">Application form for doctoral students (PDF)</a>
<a href="/teachers-2027.pdf">Call for workshop instructors (PDF)</a>
There is no participation fee for the summer school; applicants cover their own accommodation and travel.
We expect some funding options may be available."""


def page(html, title="ECON"):
    source = Source("School", "https://example.edu/school", "1", "Europe",
                    "research_training_provider", programme_key="summer")
    return Page(source.url, title, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, source, DAY)


def test_joint_deadline_preserves_student_form_and_does_not_promise_external_aid():
    with evaluation_date(DAY):
        item = apply_hard_filters(extract_candidate(page(CALL), {}), {})
        assert item.title == "3rd ECON Summer School"
        assert item.organizer == "Historical Institute"
        assert item.application_link == "https://example.edu/students-2027.pdf"
        assert item.deadline == date(2027, 1, 29)
        assert item.fee_eur == 0 and item.funding_available is None
        assert "their own accommodation" in item.fee_evidence
        assert not item.funding_scope and not deterministic_record_issues(item)
        assert financial_terms(item).accommodation == financial_terms(item).travel_support == "not_covered"
        assert "at your expense" in item.financial_summary
        assert "差旅及住宿自理" in financial_summary_zh(item)
        assert public_tier(item) == "low-fee"


def test_external_funding_referral_cannot_replace_explicit_participant_costs():
    referral = "Accepted applicants may explore funding options at their own institution."
    with evaluation_date(DAY):
        original = extract_candidate(page(CALL.replace("travel.", "travel, but " + referral)), {})
        advisory = {"page_url": original.source_url, "validated_confidence": "high",
                    "llm_extraction": {"funding": {"value": referral, "evidence_ids": ["E1"],
                                                   "resolved_evidence_texts": [referral]}}}
        [display] = merge_ai_for_homepage([original], [advisory], {"preferred_topics": []})
        assert display.funding_available is None and display.funding_evidence == original.funding_evidence
        assert public_tier(display) == "low-fee" and not deterministic_record_issues(display)


@pytest.mark.parametrize("html", [
    CALL + " Apply for a PhD position today.",
    CALL + " Doctoral programme admissions are also open.",
    CALL + " Teaching will be online.",
    CALL.replace("ECON Summer", "OTHER Summer"),
    CALL.replace("both calls", "workshops"),
    CALL.replace("students-2027", "students-2025"),
    CALL.replace("/students", "//other.example.edu/students"),
    CALL.replace("/students", "javascript:students"),
])
def test_degree_recruitment_or_ambiguous_documents_stay_excluded(html):
    assert not extract_candidate(page(html), {}, as_of=DAY)
    assert not extract_candidate(replace(page(CALL), stale_if_error=True), {}, as_of=DAY)


def test_credit_recognition_does_not_resolve_a_contradictory_cutoff():
    title = "2027 Mechanics Summer School"
    text = (title + " 23 – 27 August, 2027. This course may be validated for 2 ECTS credits in the "
            "doctoral program of Example University after acceptance by the corresponding institution. "
            "Registration deadline: Friday, 3 July, 2027. In person.")
    with evaluation_date(DAY):
        record = extract_candidate(page(text, title), {})
        assert record.source_conflicts
        assert not public_tier(apply_hard_filters(record, {}))
        assert not extract_candidate(page(text + " Apply for a PhD.", title), {})


def test_negative_faq_only_and_separate_application_fee():
    text = ("University Summer Research Program. Join a research team in June 2027. Apply now. "
            "Can high school students apply for the Summer Research Program? No. "
            "The program is intended for university students only.")
    assert research_cohort_evidence(text)
    assert not research_cohort_evidence(text.replace("No.", "Yes."))
    assert not research_cohort_evidence(text + " We also welcome high school students.")
    fee = required_participant_fee("There is an application fee of $100. For tuition and housing information, see Fees.")
    assert fee["fee"] == "" and fee["source_conflicts"]


def test_menu_filter_preserves_article_and_application_warnings():
    label = '<div class="nav-menu"><div class="nav-menu__list-item"><a>Full Degree Programs</a></div></div>'
    assert course_body(page(label + "<main>Applications closed. Apply now.</main>")).text == "Applications closed. Apply now."
    assert "Full Degree Programs" in course_body(page("<main>Apply " + label + "</main>")).text


def test_universal_stipend_with_local_housing_exception():
    award = "All participants will receive a $7,000 stipend for the summer, plus a stipend for travel, housing, and food allowance."
    scope = ("The program covers the cost of the housing; however, participants whose home permanent address "
             "is within a 30-mile radius of the Lake campus may not qualify for on-campus housing.")
    row = replace(sample_candidate({}), funding_available=True, funding_evidence=award, funding_scope=scope, fee="")
    terms = financial_terms(row)
    assert terms.accommodation == "conditional" and terms.support_status == "offered"
    assert financial_terms(replace(row, funding_scope=scope + " All awards are conditional.")).support_status != "offered"
