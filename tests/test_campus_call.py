from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.campus_call import campus_call
from research_school_radar.edition_links import visible_programme_html
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 28)
URL = "https://grad.example.edu/school"
TITLE = "Spring School 2027: AI and Chemistry"
HTML = f"""
<main><h2>{TITLE}</h2>
<div>May 24, 2027 - May 28, 2027</div>
<div>Are you a Master or PhD student interested in data?
This school is intended for students of ABC or partner universities in Europe.
Practical Workshops: Learn how to use machine learning in chemistry.
Work in small groups on research projects.</div>
<h3>Registration</h3>
<div>Registration is open until February, 12, 2027.
Participation is free of charge for ABC students.
<form method="post" action="/apply">Upload your CV
<input type="file"><input type="submit"></form></div>
<h3>Location</h3><div>Example University Campus, France</div>
<h3>Organizers</h3><div>This spring school is organized by the Graduate School and Example University</div>
</main>
"""


def school(html=HTML, *, stale=False, key="campus-school"):
    source = Source("Example School", URL, "1", "Europe", "research_training_provider", programme_key=key)
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(URL, TITLE, text, html, source, DAY, stale_if_error=stale)


@pytest.mark.parametrize("month", ["February,", "February"])
def test_restricted_student_waiver_does_not_become_a_zero_price(month):
    page = school(HTML.replace("February,", month))
    with evaluation_date(DAY):
        candidate = apply_hard_filters(extract_candidate(page, {}), {})
        assert candidate.start_date == date(2027, 5, 24)
        assert candidate.duration_days == 5
        assert candidate.deadline == date(2027, 2, 12)
        assert candidate.deadline_evidence == f"Registration is open until {month} 12, 2027."
        assert candidate.mode == "in-person" and candidate.mode_evidence == "Example University Campus, France"
        assert candidate.organizer == "Graduate School and Example University"
        assert "partner universities in Europe" in candidate.eligibility
        assert "machine learning in chemistry" in candidate.summary
        assert candidate.fee == candidate.fee_evidence == "Participation is free of charge for ABC students."
        assert candidate.fee_eur is None and candidate.funding_available is not True
        assert candidate.financial_summary == f"{candidate.fee} · Other rates not stated"
        assert financial_summary_zh(candidate) == "ABC 学生免参加费用，其他参加者的收费标准未说明"
        assert not candidate.fully_qualified
        assert public_tier(candidate) == "unresolved"
    with evaluation_date(date(2027, 2, 13)):
        expired = apply_hard_filters(extract_candidate(page, {}), {})
        assert expired.deadline_status == "closed" and not public_tier(expired)


@pytest.mark.parametrize(("old", "new"), [
    ("<main>", "<main>August 3, 2027 - August 11, 2027"),
    ("<main>", "<main>Registration deadline March 7, 2027"),
    ("<main>", "<main>Other students pay €2500."),
    ("<main>", "<main>Fully online."),
    ("<main>", "<main>Registration closed."),
    ("<h3>Registration", "<h3 hidden>Registration"),
    ('type="submit"', 'type="submit" disabled'),
    ('action="/apply"', 'action="https://other.example.org/apply"'),
    ('action="/apply"', 'action="https://[invalid"'),
    ("February, 12", "February, 30"),
    ("February, 12", "June, 12"),
    ("2027: AI", "2026: AI"),
    ("ABC students.", "ABC students. Visiting students pay a fee."),
])
def test_ambiguous_or_non_actionable_form_does_not_supply_a_cutoff(old, new):
    page = school(HTML.replace(old, new))
    assert not campus_call(page, visible_programme_html(page))


def test_require_registered_fresh_call():
    for page in (school(stale=True), school(key="")):
        assert not campus_call(page, visible_programme_html(page))


def test_organizer_evidence_survives_snippet_limit_and_form_choices_do_not_become_topics():
    dropdown = "<select><option>Engineering</option></select>"
    html = HTML.replace("Upload your CV", dropdown + " Application " * 90 + "Upload your CV")
    page = school(html)
    with evaluation_date(DAY):
        row = extract_candidate(page, {"preferred_topics": ["chemistry", "engineering"]})
        assert row.topic_keywords == ["chemistry"]
        packet = build_evidence_packet(row, [page], [], RecordAuditConfig(max_chars_per_snippet=200))
        assert any("organized by the Graduate School and Example University" in item["text"] for item in packet)


@pytest.mark.parametrize("old,new", [
    ('type="submit"', 'type="submit" disabled'),
    ('action="/apply"', 'action="https://different.example.com/apply"'),
    ("<main>", "<main>Registration closed."),
    ("<main>", "<main>Other students pay €2500."),
])
def test_readable_deadline_cannot_bypass_a_conflicting_restricted_call(old, new):
    page = school(HTML.replace("February,", "February").replace(old, new))
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(page, {}), {})
        assert row.source_conflicts and row.failed_hard_conditions and not public_tier(row)
        assert row.fee_eur is None
