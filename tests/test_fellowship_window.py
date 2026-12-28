from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.edition_links import visible_programme_html
from research_school_radar.extract import extract_candidate
from research_school_radar.fellowship_window import registered_fellowship
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 28)
TITLE = "Alex River Student Research Fellowship"
HEAD = TITLE + " | XYZ Harbor Medical Center"
PANELS = """
<button>Eligibility</button>
<div>You are encouraged to apply if you: Have completed your first year of medical school (rising M2)
at the XYZ School of Medicine. Have a career interest in oncology and cancer research.
Have identified a primary mentor and laboratory in which to conduct research.</div>
<button>Program Dates and Times</button>
<div>The River Fellowship will take place June 7 to July 30, 2027.
You are expected to commit 40 hours/week over the 8-week program period.</div>
<button>Program Components</button>
<div>Fellows will be paired with a faculty researcher at Harbor, a university medical center.</div>
<button>Stipend Award</button>
<div>River fellows will receive a stipend of $3,000 to cover summer living expenses
and $900 to support travel to a national scientific conference.</div>
"""
HTML = f"""
<title>{HEAD}</title><h1>{TITLE}</h1>
<main>
<div><ul><li>Program Dates: June 7 - July 30, 2027</li><li>Location: Boston, MA</li></ul>
<a href="https://training.xyz.edu/">APPLY NOW</a></div>
<p>The {TITLE} engages XYZ medical students in cancer research during the summer following their first year.</p>
<p>Applications are open November 16, 2026 through January 8, 2027.</p>
<nav>{PANELS}{PANELS}</nav>
</main>
"""


def page(html=HTML):
    source = Source("River", "https://harbor.example.org/fellowship", "1", "North America",
                    "research_training_provider", programme_key="river", follow_links=False)
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(source.url, HEAD, text, html, source, DAY)


def test_submission_window_does_not_replace_training_dates_or_make_conference_travel_a_benefit():
    p = page()
    profile = {"preferred_topics": ["oncology"]}
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(p, profile, as_of=DAY), profile)
        assert public_tier(row) == "funded"
    assert row.title == TITLE and row.type == "summer_research_programme"
    assert row.application_link == "https://training.xyz.edu/"
    assert row.application_opens == date(2026, 11, 16) and row.deadline == date(2027, 1, 8)
    assert row.start_date == date(2027, 6, 7) and row.end_date == date(2027, 7, 30) and row.duration_days == 54
    assert row.opening_evidence == row.deadline_evidence == "Applications are open November 16, 2026 through January 8, 2027."
    assert row.location == "Boston, MA" and row.mode_evidence == "Location: Boston, MA"
    assert "rising M2" in row.eligibility and "laboratory" in row.eligibility
    assert "$3,000" in row.funding_evidence and row.funding_evidence in p.text
    assert row.funding_type == ["stipend"] and financial_terms(row).travel_support == "unknown"
    assert "$900" not in row.financial_summary and "travel to a national scientific conference" in row.summary
    assert "oncology" in row.primary_topics and "faculty researcher" in row.summary
    assert financial_summary_zh(row) == "暑期生活津贴 $3,000"


def test_audit_binding_to_the_visible_official_button_requires_an_exact_href():
    p = page()
    row = extract_candidate(p, {}, as_of=DAY)

    def anchors(source, candidate=row):
        return [e for e in build_evidence_packet(candidate, [source], [], RecordAuditConfig())
                if e["kind"] == "application_anchor"]

    link, = anchors(p)
    assert link["source_url"] == p.url and row.application_link in link["text"] and "APPLY NOW" in link["text"]
    assert not anchors(replace(p, stale_if_error=True))
    assert not anchors(page(HTML.replace("<a href", "<a hidden href")))
    assert not anchors(page(HTML.replace("</main>", '<a href="https://other.xyz.edu/">Apply now</a></main>')))
    assert not anchors(p, replace(row, application_link="https://training.xyz.edu/wrong"))
    assert not anchors(p, replace(row, source_layer="discovery"))


@pytest.mark.parametrize("day,status", [
    (date(2026, 11, 15), "not_open"),
    (date(2026, 11, 16), "open"),
    (date(2027, 1, 8), "open"),
    (date(2027, 1, 9), "closed"),
])
def test_student_window_obeys_the_evaluation_date(day, status):
    assert extract_candidate(page(), {}, as_of=day).deadline_status == status


@pytest.mark.parametrize("old,new", [
    ("<nav>", "<nav hidden>"), ("<nav>", '<nav aria-hidden="true">'),
    ("<nav>", "<nav>Fellows can work remotely."),
    ("<nav>", "<nav>The fellowship is no longer available."),
    ("<nav>", "<nav>All students must pay tuition."),
    ("<nav>", "<nav>Participants must pay 500 USD."),
    ("<nav>", "<nav>Stipends are suspended."),
    ("<nav>", "<nav>Students will not receive the award."),
    ("<nav>", "<nav>Applications close December 31, 2026."),
    ("<nav>", "<nav>Participants can choose flexible dates."),
    ("Application", "Faculty application"),
    ("January 8, 2027", "January 8, 2026"), ("January 8, 2027", "July 8, 2027"),
    ("January 8, 2027", "February 30, 2027"),
    ("June 7 to", "June 9 to"), ("8-week", "9-week"),
    ("$3,000", "$4,000"), ("Stipend Award", "Previous year"),
    ("Location: Boston, MA", "Location: To be announced"),
    ("XYZ medical", "ABC medical"), ("primary mentor and laboratory", "subject"),
    ("training.xyz.edu", "training.xyz.edu.example.com"), ("training.xyz.edu", "user@training.xyz.edu"),
    ("APPLY NOW", "DO NOT APPLY NOW"), ("<a href", "<a hidden href"),
    ("faculty researcher", "visiting scientist"),
])
def test_conflicting_mobile_and_desktop_or_missing_facts_cannot_establish_a_fellowship(old, new):
    assert old in HTML
    p = page(HTML.replace(old, new, 1))
    assert not registered_fellowship(p, visible_programme_html(p))
    row = extract_candidate(p, {}, as_of=DAY)
    with evaluation_date(DAY):
        assert not row or not public_tier(apply_hard_filters(row, {}))


def test_no_unregistered_redirected_or_stale_call():
    p = page()
    for changed in (replace(p, url="https://other.example.org/"), replace(p, stale_if_error=True),
                    replace(p, source=replace(p.source, programme_key="")),
                    replace(p, source=replace(p.source, layer="discovery"))):
        assert not registered_fellowship(changed, visible_programme_html(changed))
