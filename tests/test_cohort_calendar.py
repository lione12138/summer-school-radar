"""A labelled duration and a numeric range need different, independent checks."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.cohort_calendar import checked_calendar
from research_school_radar.edition_links import visible_programme_html
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 28)
REU = """
<main><h1>REU Site: Engineering Research</h1>
<p>8-week immersive research experience at Hill College in Boston, MA funded by NSF</p>
<ul><li>The program starts on Monday 6/14/2027 and ends on Friday 8/6/2027.</li>
<li>Students will receive a total $5,600 stipend for the 8-week program duration.</li>
<li>Students will be housed on campus at no cost and provided with a weekly stipend for food.</li>
<li>Students will work on one of the projects above supervised directly by a Hill College faculty member.</li>
<li>Funds are available to cover travel costs at the start and end of the program.</li>
<li>To be eligible, students must be U.S. citizens enrolled in STEM undergraduate programs.</li></ul>
<ul><li>Apply through NSF ETAP gateway (<a href="https://etap.nsf.gov/award/12/opportunity/34">Link</a>).</li>
<li>Application deadline: 2/12/2027. Applications after the deadline will also be considered until spots fill.</li></ul>
</main>
"""
LAB = """
<main><h1>2027 River Summer Lab for International Students</h1>
<p>River University</p><p>A Research Experience in Paris
Join a River research group for a summer of hands-on research. Work under the guidance of faculty members.</p>
<p>Duration 7 weeks Program starts July 5, 2027 Application deadline April 1, 2027</p>
<p>Duration 7 weeks Start date July 5, 2027 (Monday) Format In-person summer research</p>
<p>Eligibility Be a current undergraduate student enrolled at one of River’s partner institutions
or an institution by invitation. 05 / APPLICATION</p>
<p>Complete the application process by April 1, 2027.
<a href="https://apply.example.edu/river">Open the application form ↗</a></p>
<p>Tuition and registration fees are waived for students from River partner institutions and institutions by invitation.
The program does not provide on-campus accommodation. Participants are expected to arrange their own housing.</p></main>
"""


def page(html):
    source = Source("Research", "https://example.edu/lab", "1", "Global", "research_training_provider",
                    programme_key="test", follow_links=False)
    soup = BeautifulSoup(html, "html.parser")
    return Page(source.url, soup.h1.get_text(), clean_space(soup.get_text(" ")), html, source, DAY)


def parse(html, day=DAY):
    with evaluation_date(day):
        row = extract_candidate(page(html), {}, as_of=day)
        return apply_hard_filters(row, {}) if row else None


def test_numeric_us_weekdays_identify_cutoff_and_keep_late_applications_out_of_counts():
    with evaluation_date(DAY):
        row = parse(REU)
        assert public_tier(row) == "funded"
    assert row.start_date == date(2027, 6, 14) and row.end_date == date(2027, 8, 6)
    assert row.duration_days == 54 and row.deadline == date(2027, 2, 12)
    assert row.deadline_evidence == "Application deadline: 2/12/2027."
    assert "after the deadline" in row.summary and "U.S. citizens" in row.eligibility
    assert row.application_link == "https://etap.nsf.gov/award/12/opportunity/34"
    assert "$5,600" in row.financial_summary and "往返差旅资助" in financial_summary_zh(row)
    assert all(q in page(REU).text for q in row.funding_evidence.split(" … "))
    assert parse(REU, date(2027, 2, 13)).deadline_status == "closed"
    no_travel = parse(REU.replace("Funds are available", "Details will follow"))
    assert "travel" not in no_travel.financial_summary.lower() and "差旅" not in financial_summary_zh(no_travel)


def test_weeks_and_start_point_are_kept_without_inventing_an_end_or_free_lodging():
    with evaluation_date(DAY):
        row = parse(LAB)
        assert public_tier(row) == "competitive"
    assert row.start_date == date(2027, 7, 5) and row.duration_days == 49 and row.end_date is None
    assert row.deadline == date(2027, 4, 1) and row.duration_evidence in page(LAB).text
    assert row.fee_eur is None and "partner institutions" in row.financial_summary
    assert "合作院校及受邀院校" in financial_summary_zh(row)
    assert "own housing" in row.summary and "undergraduate" in row.eligibility


@pytest.mark.parametrize("sample,old,new", [
    (REU, "6/14", "6/7"), (REU, "Monday", "Tuesday"), (REU, "Friday", "Thursday"),
    (REU, "2/12/2027", "2/30/2027"), (REU, "2/12/2027", "7/1/2027"),
    (REU, "Engineering", "2026 Engineering"), (REU, "8-week immersive", "6-week immersive"),
    (REU, "Application deadline", "Faculty Application deadline"),
    (REU, "supervised directly", "not supervised directly"),
    (REU, "Students will receive", "Prior offerings: Students will receive"),
    (REU, "etap.nsf.gov", "etap.nsf.gov.example.com"),
    (REU, "Apply through NSF ETAP", "Formerly: Apply through NSF ETAP"),
    (REU, "</main>", "Students will not receive a stipend this year.</main>"),
    (LAB, "7 weeks Start", "6 weeks Start"), (LAB, "2027 (Monday)", "2027 (Tuesday)"),
    (LAB, "July 5, 2027 (Monday)", "July 6, 2027 (Tuesday)"),
    (LAB, "by April 1", "by March 1"), (LAB, "Open the application", "Do not open the application"),
    (LAB, "https://apply.example.edu/river", "javascript:alert(1)"),
    (LAB, "River partner", "Different partner"),
    (LAB, "</main>", "Tuition of CNY 12000 is required.</main>"),
    (LAB, "</main>", "Student program starts on 08/04/2027.</main>"),
])
def test_conflicts_do_not_recover_a_public_call(sample, old, new):
    assert old in sample
    row = parse(sample.replace(old, new))
    assert not row or not public_tier(row)


@pytest.mark.parametrize("sample", [REU, LAB])
def test_untrusted_stale_unavailable_or_conflicting_calls_are_not_used(sample):
    original = page(sample)
    for p in [replace(original, stale_if_error=True), replace(original, url="https://other.example.org/"),
              replace(original, source=replace(original.source, programme_key="")),
              replace(original, source=replace(original.source, layer="discovery"))]:
        assert not checked_calendar(p, visible_programme_html(p), p.text)
    for warning in ["High-school students welcome.", "Participants will work remotely.",
                    "Applications are no longer being accepted.", "All dates are tentative.",
                    "Applicants may choose their own dates.", "A virtual course."]:
        row = parse(sample + warning)
        assert not row or not public_tier(row)
