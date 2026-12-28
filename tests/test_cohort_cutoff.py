from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.localization import financial_summary_zh
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.stipend_terms import stipend_terms
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 28)
URL = "https://science.example.edu/reu"
PORTAL = '<h3>Application Portal</h3><p><a href="https://forms.example.edu/surf">Apply here!</a></p>'
WINDOW = f"""
<h1>Summer Undergraduate Research Fellowship (SURF)</h1>
<p>Summit University invites undergraduates for an eight-week summer research program in engineering.</p>
<p>All costs associated with participation in the 2027 SURF Cohort will be fully covered by Summit Engineering,
including transportation, housing, and meals.</p>
<p>8-week summer research experience in a Summit Engineering lab group</p>
<p>Mentorship and networking, cohort events on Summit's campus</p>
<p>$5,000 stipend upon successful completion of the program</p>
<h3>Application Window</h3><p>Nov 1, 2026 - Feb 1, 2027 @ 11:59pm PT</p>
<h3>Program Dates</h3><p>June 19, 2027 - August 14, 2027</p>
{PORTAL}<h3>Faculty Hosts &amp; Projects</h3><p>2027 SURF Host Labs</p>
<h3>Virtual Information Sessions</h3><p>January 12, 2027 | 12pm-1pm</p>
{PORTAL}<h4>Application Dates</h4><p>Application dates: Nov 1, 2026 - Feb 1, 2027</p>
<h4>Program Eligibility - Applicants must</h4>
<p>Be a full-time undergraduate student. Be fully available for the entirety of the program.
International students must have CPT authorization after admission to the program.</p>
"""
REU = """
<h1>Research Experiences for Undergraduates</h1>
<p>Each student will be associated with a specific research project,
where they will work closely with their faculty research mentor.</p>
<p>Students receive $500 weekly stipend, $100 weekly for food, up to $400 in travel expenses to and from
Reston, and lodging in the RU dorms. For the 10-week program REU students will be paid a stipend of $5,000
and will be given an additional $1,000 to cover food costs.</p>
<p>For full consideration, please submit your application by February 15, 2027.</p>
<p>Research projects will focus on plasma physics in laboratory experiments.</p>
<h3>Who should apply?</h3>
<p>Be majoring in physics or astronomy undergraduate degree programs
(baccalaureate or associate and part-time or full-time). No citizenship requirement.</p>
<h3>When is the program?</h3><p>May 24, 2027 – July 30, 2027</p>
<h3>Where is the program?</h3><p>Reston University in Reston, VA</p>
<p>The 2027 Research Experience for Undergraduates (REU) is an onsite program.</p>
<p>All interested applicants should apply at:
<a href="https://etap.nsf.gov/award/300/opportunity/1">https://etap.nsf.gov/award/300/opportunity/1</a></p>
<p>For full consideration, please submit your application by February 15, 2027.</p>
"""
FORM = '<a href="https://forms.example.edu/apply">Application form</a>'
PRIORITY = f"""
<h1>Valley Astronomy</h1><p>{FORM}. Due January 22, 2027.</p>
<h1>Summer Research Program 2027</h1>
<p>Students will be assigned directly to individual faculty members.</p>
<p>Valley University has a tradition of summer undergraduate research. See also the separate chemistry program.</p>
<p>Research Areas: Planetary Science</p>
<p>Stipend: $6000 for 10 weeks. Plus free on-campus apartment-style accommodation.
Some of the positions will be funded by outside grants. Other applicants
will apply for university funding. Department funding may also be possible.</p>
<p>Dates: May 24, 2027 - July 30, 2027</p>
<p>Location in Central Valley</p><p>Our location is rural.</p>
<p>Presentation of results at campus-wide poster session</p>
<p>{FORM}. For full consideration, applications must be received by January 22, 2027.
Applications received after this date will be considered if openings remain.</p>
"""


def read(html, today=DAY, *, key="cohort", stale=False):
    soup = BeautifulSoup(html, "html.parser")
    source = Source("Campus", URL, "1", "North America", "research_training_provider", programme_key=key)
    page = Page(URL, soup.h1.get_text(), clean_space(soup.get_text(" ")), html, source, today, stale_if_error=stale)
    with evaluation_date(today):
        row = extract_candidate(page, {"preferred_topics": ["engineering", "physics", "astronomy", "chemistry"]},
                                as_of=today)
        return apply_hard_filters(row, {}) if row else None


def test_corroborated_window_preserves_opening_and_distinguishes_information_session():
    with evaluation_date(DAY):
        row = read(WINDOW)
        assert public_tier(row) == "funded"
    assert row.application_opens == date(2026, 11, 1) and row.deadline == date(2027, 2, 1)
    assert "11:59pm PT" in row.deadline_evidence and "CPT" in row.eligibility
    assert "upon successful completion" in row.funding_evidence
    assert not row.fee and row.fee_eur is None
    assert "完成项目后发放 $5,000" in financial_summary_zh(row)
    assert "successful completion" in row.financial_summary and financial_terms(row).meals == "covered"
    assert not stipend_terms(replace(row, start_date=date(2028, 6, 19)))
    assert row.mode == "in-person" and "campus" in row.mode_evidence
    assert row.topic_keywords == ["engineering"]
    assert read(WINDOW, date(2026, 10, 31)).deadline_status == "not_open"
    assert read(WINDOW, date(2027, 2, 2)).deadline_status == "closed"


def test_repeated_priority_call_does_not_extend_deadline_or_guarantee_every_grant():
    with evaluation_date(DAY):
        row = read(PRIORITY)
        assert public_tier(row) == "competitive"
    assert row.deadline == date(2027, 1, 22) and "full consideration" in row.deadline_evidence
    assert "full consideration" in row.summary and "openings remain" in row.summary
    assert "will apply for" in row.funding_scope and row.topic_keywords == ["astronomy"]
    assert "$6000" in row.financial_summary and "另行申请" in financial_summary_zh(row)
    assert financial_terms(row).accommodation == "conditional"
    assert read(PRIORITY, date(2027, 1, 23)).deadline_status == "closed"


def test_remove_only_the_enrollment_criterion_and_keep_original_reu_evidence():
    with evaluation_date(DAY):
        row = read(REU)
        assert public_tier(row) == "funded"
    assert row.organizer == "Reston University" and row.location == "Reston, VA"
    assert row.deadline == date(2027, 2, 15) and "full consideration" in row.deadline_evidence
    assert "undergraduate degree programs" in row.eligibility and "$5,000" in row.funding_scope
    assert "full consideration" in row.summary and row.topic_keywords == ["physics"]
    assert row.application_link == "https://etap.nsf.gov/award/300/opportunity/1"
    assert "津贴 $5,000" in financial_summary_zh(row) and "差旅补助上限 $400" in financial_summary_zh(row)
    assert "food allowance" in row.financial_summary
    assert not stipend_terms(replace(row, duration_days=36))
    assert not stipend_terms(replace(row, funding_scope="Only some participants qualify."))


@pytest.mark.parametrize("sample,old,new", [
    (WINDOW, "Nov 1, 2026", "Nov 1, 2025"), (WINDOW, "Feb 1, 2027", "Feb 5, 2027"),
    (WINDOW, "2027 SURF Cohort", "2026 SURF Cohort"), (WINDOW, "8-week", "5-week"),
    (WINDOW, "lab group", "tour"), (WINDOW, "forms.example.edu", "other.example.edu"),
    (WINDOW, "Virtual Information Sessions", "Virtual Research Option"),
    (PRIORITY, "Due January 22", "Due January 28"), (PRIORITY, "assigned directly", "not assigned directly"),
    (PRIORITY, "Department funding may", "No funds"), (PRIORITY, "campus-wide", "online"),
    (REU, "February 15", "February 16"), (REU, "onsite", "online"), (REU, "$5,000", "$6,000"),
    (REU, "work closely", "not work"), (REU, "etap.nsf.gov", "etap.nsf.gov.example.org"),
])
def test_repeated_call_with_a_contradiction_is_not_published(sample, old, new):
    assert old in sample
    row = read(sample.replace(old, new, 1))
    assert not row or row.failed_hard_conditions or not public_tier(row)


@pytest.mark.parametrize("sample", [WINDOW, PRIORITY, REU])
def test_stale_or_mixed_call_cannot_overrule_exclusions(sample):
    for row in [read(sample, stale=True), read(sample, key=""),
                read(sample + " Apply for degree programs here."),
                read(sample + " Applications are no longer being accepted."),
                read(sample + " Our program can be completed remotely.")]:
        assert not row or row.failed_hard_conditions or not public_tier(row)
