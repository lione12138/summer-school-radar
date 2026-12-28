from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.cohort_prose import prose_cohort
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import stipend_and_travel_cap
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 28)
CALL = """
<main>
<h1>Summer Programme for Undergraduate Research (STAR) at Valley University</h1>
<a href="https://admissions.valley.example.edu/register/">Apply now</a>
<p>The application for STAR '27 is now open and the deadline is January 22, 2027.</p>
<p>Complete the online application. STAR ’27 is scheduled to begin Tuesday, June 1, 2027
and conclude Friday, August 6, 2027. Participants must provide a full-time effort
and be present for the full duration of the programme.</p>
<p>Applicants selected to participate in STAR receive a stipend and are provided housing on an as-needed basis.
The stipend for 2027 is $4,500.00, and is provided to participants in two equal payments.
Participants living outside the greater River City area are provided with housing at no additional cost.
Participants are not provided with reimbursement for travel nor do they typically receive a meal plan.</p>
For the 2027 programme, participants are scheduled to attend from June 1 through August 6.
STAR takes place at Valley University in River City, Missouri.
STAR participants may explore research in atmospheric science. Applicants indicate their interests.
Faculty members review applications and select the students they wish to host.
STAR is intended for undergraduate students currently enrolled at an accredited university.
International students studying at domestic institutions on a F-1 visa are eligible to apply.
The F-1 status is required for participation.
Are meals provided? Participants do not typically receive a meal plan.
</main>
"""


def page(html=CALL):
    source = Source("Valley University", "https://www.valley.example.edu/star", "1", "North America",
                    "research_training_provider", programme_key="star", follow_links=False)
    return Page(source.url, "STAR | Valley University", clean_space(BeautifulSoup(html, "html.parser").get_text(" ")),
                html, source, DAY)


def test_narrative_cohort_recovers_only_attested_benefits_and_dates():
    p = page()
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(p, {}, as_of=DAY), {})
        assert public_tier(row) == "funded"
    assert row.type == "summer_research_programme" and row.organizer == "Valley University"
    assert row.location == "River City, Missouri" and row.mode == "in-person"
    assert row.start_date == date(2027, 6, 1) and row.end_date == date(2027, 8, 6) and row.duration_days == 67
    assert row.deadline == date(2027, 1, 22) and row.deadline_status == "open"
    assert "F-1 status" in row.eligibility and "Faculty members" in row.summary
    assert row.funding_type == ["stipend"] and "$4,500" in row.funding_evidence
    assert stipend_and_travel_cap(row) == ("$4,500", "")
    mismatch = replace(row, funding_evidence=row.funding_evidence.replace("2027", "2026"))
    assert stipend_and_travel_cap(mismatch) == ("", "")
    assert "outside" in row.funding_scope and "not provided" in row.funding_scope
    assert row.financial_summary == f"$4,500 stipend · {row.funding_scope}"
    assert financial_summary_zh(row) == "津贴 $4,500 · 住宿有地区限制 · 差旅不报销"
    assert not row.fee and row.fee_eur is None and row.application_link == p.url
    for quote in (row.mode_evidence, row.funding_evidence, row.funding_scope, row.summary,
                  row.duration_evidence, row.deadline_evidence):
        assert quote and quote in p.text
    after = date(2027, 1, 23)
    with evaluation_date(after):
        assert extract_candidate(p, {}, as_of=after).deadline_status == "closed"


@pytest.mark.parametrize(("old", "new"), [
    ("Tuesday,", "Wednesday,"),
    ("STAR ’27", "STAR ’28"),
    ("STAR '27", "OTHER '27"),
    ("January 22, 2027", "July 1, 2027"),
    ("For the 2027", "For the 2026"),
    ("June 1 through", "June 3 through"),
    ("$4,500.00", "$4,500 or $4,200"),
    ("The stipend for 2027", "The stipend for 2026"),
    ("participate in STAR receive", "participate in BETA receive"),
    ("Faculty members", "Companies"),
    ("and be present", "and may be present"),
    ("at Valley University in", "at Another University in"),
    ("https://admissions.valley.example.edu", "https://valley.example.edu.other.example.org"),
    ("<a ", "<a hidden "),
    ("<p>Complete", "<p hidden>Complete"),
    ("The F-1 status", "Temporary status"),
    ("The F-1 status", "The J-1 status"),
    ("</main>", "<h1>Another course</h1></main>"),
    ("</main>", "Programme dates July 1 to July 31, 2027.</main>"),
    ("</main>", "Application deadline: February 28, 2027.</main>"),
    ("</main>", "Attendance begins July 1.</main>"),
    ("</main>", "STAR 2028 applications are open.</main>"),
    ("</main>", "Travel expenses are covered.</main>"),
    ("</main>", "This course runs online.</main>"),
    ("</main>", "Applications are closed.</main>"),
    ("</main>", "Stipends are not guaranteed.</main>"),
    ("</main>", "Programme fee $4,500.</main>"),
])
def test_missing_ambiguous_or_unrelated_evidence_is_not_recovered(old, new):
    assert old in CALL
    assert not prose_cohort(page(CALL.replace(old, new)))


def test_registered_primary_page_and_fresh_text_required():
    p = page()
    assert not prose_cohort(replace(p, source=replace(p.source, programme_key="")))
    assert not prose_cohort(replace(p, source=replace(p.source, layer="discovery")))
    assert not prose_cohort(replace(p, stale_if_error=True))
    assert not prose_cohort(replace(p, url=p.url + "/other"))
    assert not prose_cohort(replace(p, text=p.text.replace("January 22", "January 20")))
