"""Single-course facts must not be confused with navigation or early-bird offers."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.provider_content import labelled_school
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml


TODAY = date(2026, 12, 29)
PROFILE = load_yaml(Path("config/profile.yaml"))
TITLE = "Advanced Thin Film Physics"
TABLE = """<table>
    <thead><tr><th>Course dates</th><th>2–13 August 2027, (two-week course, 10 study days)</th></tr></thead>
    <tbody><tr><th>Course fee</th><td>600 EUR</td></tr>
    <tr><th>Course format</th><td>summer course</td></tr>
    <tr><th>Study group</th><td>Bachelor's, master's and PhD students</td></tr>
    <tr><th>Study field</th><td>Materials science and chemistry</td></tr>
    <tr><th>Location</th><td>Laboratory of Physics, Campus 5, Tartu</td></tr></tbody></table>"""
HTML = f"""<title>{TITLE} | University</title>
    <nav><ul><li><a>Doctoral programmes and centres</a></li></ul></nav>
    <h1>{TITLE}</h1><p>University Summer School</p>
    {TABLE}
    <div>Applications open 15 March – 20 April 2027. Apply by 21 March for a 10% discount on the course fee.</div>
    <p>Online application form. Proof of payment of the application fee (25 EUR)</p>
    <ul><li>The application fee of 25 EUR must be paid by the application deadline (20 April) at the latest.
    The application fee is non-refundable.</li>
    <li>The course fee is <strong>6</strong>00 EUR. Includes: study materials. Not included: meals and travel.</li></ul>
    <aside>Future study options Physics The Physics programme is a 1-year online programme for teachers.
    Read more about MSc in Physics</aside>"""


def page(html=HTML):
    source = Source("University", "https://example.edu/thin-films", "1", "Europe", "research_training_provider",
                    programme_key="thin-films", health_id="thin-films", follow_links=False)
    soup = BeautifulSoup(html, "html.parser")
    return Page(source.url, soup.title.get_text(), clean_space(soup.get_text(" ")), html, source, TODAY)


@pytest.mark.parametrize("day,status,tier", [
    (TODAY, "not_open", ""),
    (date(2027, 3, 25), "open", "self-funded"),
    (date(2027, 5, 1), "closed", ""),
])
def test_table_distinguishes_admissions_discount_and_required_cost(day, status, tier):
    original = page()
    with evaluation_date(day):
        row = apply_hard_filters(extract_candidate(original, PROFILE, as_of=day), PROFILE)
        assert row.title == TITLE
        assert (row.start_date, row.end_date) == (date(2027, 8, 2), date(2027, 8, 13))
        assert (row.application_opens, row.deadline) == (date(2027, 3, 15), date(2027, 4, 20))
        assert row.deadline_status == status and public_tier(row) == tier
        assert row.mode == "in-person" and "Tartu" in row.location
        assert row.fee_eur == 625 and "600 EUR" in row.fee and "25 EUR" in row.fee
        assert "10% discount" in row.deadline_evidence and not row.funding_available
        assert "non-refundable" in row.fee_evidence
        for quote in (row.duration_evidence, row.opening_evidence, row.deadline_evidence,
                      row.mode_evidence, row.fee_evidence, row.eligibility):
            assert quote and quote in original.text


@pytest.mark.parametrize("html", [
    HTML + TABLE,
    HTML.replace("600 EUR", "600 EUR for one week, 850 EUR for two weeks"),
    HTML.replace("600 EUR", "800 EUR"),
    HTML + "<p>Additional mandatory fee: EUR 200.</p>",
    HTML.replace("25 EUR must", "15 EUR must"),
    HTML.replace("2–13 August 2027", "2–6 August 2027 or 2–13 August 2027"),
    HTML.replace("20 April 2027", "20 September 2027"),
    HTML.replace("<table>", "<table hidden>"),
    HTML.replace("<div>Applications", "<div aria-hidden='true'>Applications"),
    HTML.replace("summer course", "online course"),
    HTML + "<p>Application deadline: 12 March 2027.</p>",
    HTML + "<p>Applications are closed.</p>",
])
def test_ambiguous_terms_do_not_unlock_course_from_navigation(html):
    assert not labelled_school(page(html))
    assert extract_candidate(page(html), PROFILE, as_of=TODAY) is None


def test_only_verified_registry_pages_allow_named_course_table():
    p = page()
    assert not labelled_school(replace(p, stale_if_error=True))
    assert not labelled_school(replace(p, source=replace(p.source, layer="discovery")))
    assert not labelled_school(replace(p, text=p.text.replace("25 EUR", "85 EUR")))


def test_remote_teaching_requires_a_separate_attendance_check():
    p = page(HTML + "<p>Join an online lecture and a practical session.</p>")
    with evaluation_date(date(2027, 3, 28)):
        row = apply_hard_filters(extract_candidate(p, PROFILE), PROFILE)
        assert row.mode == "uncertain" and row.deadline_status == "open"
        assert not public_tier(row)


ENROLMENT = """<title>Coastal Science Summer Course | Institute</title><article>
<h1>Coastal Science Summer Course</h1>
<p>An intensive marine research programme with field sampling, laboratory analysis and research projects.
The next course will take place from 4 until 16 July 2027.</p>
<h2>Admission requirements</h2><p>Applicants must have completed a BSc in marine sciences.</p>
<p>Students must have EU nationality or hold an appropriate residence permit.</p>
<h2>Course enrolment</h2><p>The Coastal Science Summer Course will take place 4-16 July 2027.
Please complete <a href="https://forms.example.edu/register">this registration form</a>.</p>
Last day to register is 31 March 2027. Decisions will be announced on 15 April 2027.
<h2>Course location and fee</h2><p>The course is being held at Coastal Institute on Texel.
Participants will be staying at the island campus. A contribution of 530 Euro is charged for lodging and meals.</p>
</article>"""
HYBRID = """<title>Research Summer School | Institute</title><article><h1>Research Summer School</h1>
<p>Global health researchers will lead lectures and group work on emerging infectious diseases.</p>
<div><strong>Date &amp; time:</strong> 28 Jun. 2027, 09:00 - 02 Jul. 2027, 17:00 CEST (Europe/Brussels)</div>
<div><strong>Place:</strong> Paris</div><div><strong>Format:</strong> On-site and online</div>
<div><strong>Registration deadline:</strong> 15 February 2027, 23:30 CET (Europe/Brussels)</div>
<a href="https://forms.example.edu/apply">Apply now!</a>
<ul><li>2 online sessions including an introduction.</li><li>Onsite courses from 28 June to 2 July in Paris.</li></ul>
<p>The summer school is free of charge. Check travel funding options with your home institution.</p>
<h5>Eligibility requirements</h5><ul><li>Master and PhD students.</li><li>Enrolment at a member university.</li></ul>
<p>Applications are open until 15th of February 2027</p>
<a href="https://forms.example.edu/apply">Apply</a></article>"""


def _registered(html, day=TODAY):
    p = page(html)
    with evaluation_date(day):
        row, = extract_with_programme_evidence([p], PROFILE)
        row = apply_hard_filters(row, PROFILE)
        for quote in (row.summary, row.eligibility, row.deadline_evidence, row.duration_evidence,
                      row.mode_evidence, row.fee_evidence):
            assert quote and quote in p.text
        return row, public_tier(row)


def test_required_residence_contribution_is_not_tuition_waiver_or_a_grant():
    row, tier = _registered(ENROLMENT)
    assert row.duration_days == 13 and row.start_date == date(2027, 7, 4)
    assert row.deadline == date(2027, 3, 31) and row.mode == "in-person"
    assert "residence permit" in row.eligibility and "BSc" in row.eligibility
    assert row.fee_eur == 530 and "lodging and meals" in row.fee_evidence
    terms = financial_terms(row)
    assert terms.accommodation == terms.meals == "included" and terms.travel_support == "unknown"
    assert "食宿费 530 欧元" in financial_summary_zh(row) and "lodging and meals" in row.financial_summary
    assert financial_terms(replace(row, fee_eur=450)).meals == "unknown"
    assert tier == "self-funded" and not row.funding_available
    assert not _registered(ENROLMENT, date(2027, 4, 1))[1]


def test_timed_programme_requires_real_onsite_block_and_keeps_membership_restriction():
    row, tier = _registered(HYBRID)
    assert row.start_date == date(2027, 6, 28) and row.end_date == date(2027, 7, 2)
    assert row.duration_days == 5 and row.mode == "hybrid" and row.location == "Paris"
    assert row.deadline == date(2027, 2, 15) and "23:30 CET" in row.deadline_evidence
    assert "member university" in row.eligibility and "online sessions" in row.mode_evidence
    assert tier == "low-fee" and row.fee_eur == 0 and not row.funding_available
    assert "免课程费" in financial_summary_zh(row)
    assert financial_terms(row).travel_support == "unknown"
    assert not _registered(HYBRID, date(2027, 2, 16))[1]


def test_only_matching_fresh_course_page_can_supply_rest_of_long_eligibility():
    eligibility = "Applicants must be enrolled. " * 40 + "Applicants also need a residence permit."
    row, _ = _registered(ENROLMENT)
    row.eligibility = eligibility
    p = page(ENROLMENT + f"<p>{eligibility}</p>")

    def excerpts(source):
        packet = build_evidence_packet(row, [source], None, RecordAuditConfig())
        return [item["text"] for item in packet if item["kind"] == "eligibility_extract"]

    parts = excerpts(p)
    assert len(parts) == 2 and " ".join(parts) == eligibility
    assert len(excerpts(replace(p, stale_if_error=True))) == 1
    assert len(excerpts(replace(p, source=replace(p.source, programme_key="different")))) == 1


@pytest.mark.parametrize("html", [
    ENROLMENT.replace("4-16 July", "4-15 July"),
    ENROLMENT.replace("Euro", "USD"), ENROLMENT.replace("is charged", "may be charged"),
    ENROLMENT.replace("Participants will be staying", "Participants can optionally stay"),
    ENROLMENT.replace("31 March", "31 October"),
    ENROLMENT.replace("this registration form", "other links"),
    HYBRID.replace("28 June to 2 July", "28 June to 1 July"),
    HYBRID.replace("in Paris.", "in Lille."),
    HYBRID.replace("On-site and online", "Online only"),
    HYBRID.replace("15th of", "16th of"),
    HYBRID.replace("09:00", "29:70"),
    HYBRID.replace("https://forms.example.edu/apply", "javascript:void(0)"),
    HYBRID.replace("example.edu/apply", "example.edu/stale", 1),
    HYBRID.replace("<ul><li>Master", "<ul hidden><li>Master"),
    HYBRID.replace("free of charge.", "free of charge for members only."),
    HYBRID + "<p>Registration is closed.</p>",
    HYBRID + "<p>Registration is closed. See also 25–29 July 2027.</p>",
    HYBRID + "<p>Format: Remote</p>",
    HYBRID + "<p>Other event: 25–29 July 2027.</p>",
    ENROLMENT + "<p>Course fee: €250.</p>",
    HYBRID + "<p>Course fee: €250.</p>",
    ENROLMENT + "<p>Registration fee: USD 100.</p>",
    HYBRID + "<p>Registration fee: 150 CHF.</p>",
])
def test_disagreeing_course_evidence_does_not_recover_a_public_offer(html):
    p = page(html)
    with evaluation_date(TODAY):
        assert not labelled_school(p).get("programme_confirmed")
        assert not any(public_tier(apply_hard_filters(c, PROFILE))
                       for c in extract_with_programme_evidence([p], PROFILE))
