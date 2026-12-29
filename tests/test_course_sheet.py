"""Evidence checks for a registered campus school with a summary and detailed tariff."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, record_context
from research_school_radar.registered_call import labelled_call
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_detail import _official_evidence, render_opportunity_detail
from research_school_radar.utils import clean_space, load_yaml

TODAY = date(2026, 12, 29)
PROFILE = load_yaml(Path("config/profile.yaml"))
SOURCE = Source("University of Lakes Planetary Science Summer School", "https://school.example.edu/planetary",
                "1", "Europe", "research_training_provider", health_id="planetary", programme_key="planetary",
                follow_links=False)
SHEET = """<title>Planetary Science Summer School</title><h1>Planetary Science Summer School</h1>
<p>Period: 7 – 11 June 2027</p><p>Application Deadline: 9 April 2027</p>
<p>Program Intensity: Full-time</p><p>ECTS: 3</p><p><strong>Tuition f</strong>ees: 500€</p>
<p>The Summer School provides graduate training in planetary geology and geosciences.</p>
<p>The Summer School will be activated with at least 5 students.
The maximum number of participants is set to 24 students.</p>
<p>The Summer School will be held on campus, in Lakeside, at Department of Science, Main Street, 28.</p>
<h3>Aim</h3><p>Learn to interpret field data.</p>
<h3>Who can apply</h3>Graduate students in Earth Sciences.
<h3>Application</h3>Admission Requirements Earth Sciences BSc and English level B2.
Required Documents A statement of purpose and an official transcript.
Application has to be submitted via the portal following the instructions of the
<a href="/guide">How to apply page</a>.
<h3>Fees</h3>Tuition fees: 500€ Pay fees by Debit/Credit Card or PayPal online using the Payment Form.
Please pay only after receiving the admission letter.
REFUND POLICY: Participants receive a refund in the unlikely event that the Summer School is canceled by the organizers.
Contacts Registrar"""
DISTANCE = "The program will be activated also in distance learning mode (TEAMS platform)."
HYBRID = SHEET.replace("<h3>Aim", f"<p>{DISTANCE}</p><h3>Aim")


def scan(html=SHEET, stale=False, source=SOURCE):
    doc = BeautifulSoup(html, "html.parser")
    page = Page(source.url, doc.title.get_text(), clean_space(doc.get_text(" ")), html, source, TODAY, stale)
    with evaluation_date(TODAY):
        rows = extract_with_programme_evidence([page], PROFILE)
        row = apply_hard_filters(rows[0], PROFILE) if rows else None
        return row, page, public_tier(row) if row else ""


@pytest.mark.parametrize("join", [", in", " in"])
def test_verified_venue_and_repeated_tuition_only_qualify_for_paid_directory(join):
    row, page, tier = scan(SHEET.replace("campus, in", "campus" + join))
    assert tier == "self-funded" and row.location == "Lakeside" and row.duration_days == 5
    assert "at least 5 students" in row.mode_evidence and "Main Street" in row.mode_evidence
    assert "Graduate students" in row.eligibility and "English level B2" in row.eligibility
    assert row.fee_eur == 500 and not row.funding_available
    assert row.application_link == page.url and row.deadline == date(2027, 4, 9)
    packet = build_evidence_packet(row, [page], None, RecordAuditConfig())
    for quote in (row.eligibility, row.deadline_evidence, row.duration_evidence, row.mode_evidence, row.fee_evidence):
        assert quote and quote in page.text and any(quote in entry["text"] for entry in packet)


def test_long_audience_introduction_keeps_the_full_formal_list_as_evidence():
    audience = "The school welcomes students and researchers from different academic backgrounds. " * 18
    admission = "Admission Requirements Being either medical students, PhD students, or early-career researchers."
    sheet = (SHEET.replace("Graduate students in Earth Sciences.", audience)
             .replace("Admission Requirements Earth Sciences BSc and English level B2.", admission)
             .replace("28.", "28 ."))
    row, page, tier = scan(sheet)
    assert tier == "self-funded" and row.eligibility == admission
    packet = build_evidence_packet(row, [page], None, RecordAuditConfig())
    assert any(entry["text"] == admission for entry in packet)
    assert not scan(sheet.replace(audience, audience + " Only local students are eligible."))[2]
    assert not scan(sheet.replace(admission, "Admission Requirements As described above for students."))[2]
    assert not scan(sheet.replace(admission, "Admission Requirements None."))[2]


def test_unrelated_campus_announcement_keeps_the_regular_attendance_checks():
    _, page, _ = scan("""<title>Planetary Science Summer School</title><h1>Planetary Science Summer School</h1>
        <p>The Summer School will be held on campus in Lakeside, from 7 – 11 June 2027.</p>
        Program Intensity: Full-time. Who can apply? Graduate students. Tuition: 500€.""")
    assert "attendance_unconfirmed" not in labelled_call(page)


def test_full_campus_course_with_separate_distance_option_quotes_both_statements():
    row, page, tier = scan(HYBRID)
    assert tier == "self-funded" and row.mode == "hybrid" and row.location == "Lakeside"
    assert f"Main Street, 28. {DISTANCE}" in row.mode_evidence and row.mode_evidence in page.text
    packet = build_evidence_packet(row, [page], None, RecordAuditConfig())
    assert any(row.mode_evidence in entry["text"] for entry in packet)


@pytest.mark.parametrize("sheet", [SHEET, HYBRID], ids=["on-campus", "remote-option"])
def test_registered_attendance_quote_requires_matching_document_and_survives_snapshot(sheet):
    row, page, _ = scan(sheet)
    row = candidate_from_mapping(candidate_to_dict(row))
    assert row.mode_evidence in page.text
    evidence = _official_evidence(row)["mode"]
    assert evidence["text"] == row.mode_evidence and evidence["url"] == row.source_url
    assert record_context(row)["attendance_details"] == row.mode_evidence
    with evaluation_date(TODAY):
        html = render_opportunity_detail(row)
    assert row.mode_evidence in BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    if sheet == HYBRID:
        assert "On campus or online" in html and "可到校或在线参加" in html
    for invalid in (
        replace(row, source_layer="discovery", discovery_verified=False),
        replace(row, mode_evidence="Edited by a model"),
        replace(row, evidence_excerpts={}),
        replace(row, evidence_sources={**row.evidence_sources, "mode": "https://unrelated.example/"}),
        replace(row, evidence_sources={**row.evidence_sources, "mode_evidence": "https://unrelated.example/"}),
    ):
        assert "mode" not in _official_evidence(invalid)


def test_syllabus_references_are_not_previous_cohorts_or_attendance_evidence():
    syllabus = ("The program of the school is the following: DAY 1 Sensors (Smith et al., 2025, SRL; "
                "White et al., 2024, SRL). DAY 2 An exercise on hybrid networks (Jones et al., 2026, Seismica).")
    school = HYBRID.replace("geosciences.", "geosciences. " + syllabus)
    row, _, tier = scan(school)
    assert tier == "self-funded" and row.mode == "hybrid"
    assert "networks" not in row.mode_evidence and DISTANCE in row.mode_evidence
    assert not scan(school.replace(f"<p>{DISTANCE}</p>", ""))[2]
    assert not scan(school.replace("REFUND POLICY:", "REFUND POLICY: After 7 May 2026 no refunds."))[2]
    assert not scan(school.replace("DAY 2", "DAY 2 Previous intake 2026."))[2]


def test_conditional_seats_do_not_become_a_fixed_open_deadline():
    sentence = "The number of participants is limited, and registrations will be accepted until there are available seats."
    assert not scan(HYBRID.replace("geosciences.", "geosciences. " + sentence))[2]


def test_history_between_sheet_and_capacity_and_repeated_address():
    history = ("The school is at its fifth edition, the first two editions (2016 and 2018) "
               "having been held in Lakeside and the fourth was held in Lakeside in 2025.")
    school = (SHEET.replace("in Lakeside, at", "in Lakeside, in Lakeside, at")
              .replace("geosciences.</p>", f"geosciences.</p><p>{history}</p>"))
    row, page, tier = scan(school)
    assert tier == "self-funded" and row.location == "Lakeside"
    assert "in Lakeside, in Lakeside" in row.mode_evidence and row.mode_evidence in page.text
    assert not scan(school.replace("in Lakeside, at", "in Hilltown, at"))[2]
    assert not scan(school.replace("in 2025.", "in 2028."))[2]
    assert not scan(school.replace("in 2025.", "in 2025. Refunds end in 2026."))[2]
    assert not scan(school.replace("in 2025.", "in 2025, with a deadline in 2026."))[2]


def test_selection_policy_does_not_hide_the_location_or_replace_the_application_deadline():
    selection = ("Please note that the first 15 applicants will be automatically accepted on a first come, "
                 "first served basis. The remaining applications will be evaluated by the committee, "
                 "and priority will be given to candidates whose background matches the course.")
    school = (SHEET.replace("24 students.</p>", f"24 students.</p><p>{selection}</p>")
              .replace("Please pay only", "The deadline for payment is set for 20 May 2027. Please pay only"))
    row, page, tier = scan(school)
    assert tier == "self-funded" and row.deadline == date(2027, 4, 9)
    assert row.mode_evidence in page.text and selection in row.mode_evidence
    assert not scan(school.replace("first 15", "first 25"))[2]
    assert not scan(school.replace("the course.", "the course. Only day one is on campus."))[2]
    assert not scan(school.replace("the course.", "the course. Applications close when full."))[2]
    contacts = ("<p>The summer school is organized by Dr. Sam Lake ( sam@example.edu ) "
                "and Prof. Clara Doe ( clara@example.edu ).</p>")
    notice = ("The maximum number of participants is set at 24. The first 15 eligible applications received "
              "will be admitted automatically (first come, first served) . The remaining 9 places will be "
              "assigned based on the evaluation of the submitted documents.")
    separated = school.replace("<p>The Summer School will be held", contacts + "<p>The Summer School will be held")
    separated = separated.replace("<h3>Fees", "IMPORTANT NOTICE: " + notice + " <h3>Fees")
    row, page, tier = scan(separated)
    assert tier == "self-funded" and "@" not in row.mode_evidence
    assert _official_evidence(row)["eligibility"]["text"] == notice
    packet = build_evidence_packet(row, [page], None, RecordAuditConfig())
    assert any(item["kind"] == "selection_criteria" and notice == item["text"] for item in packet)
    for sources in ([replace(page, stale_if_error=True)], [replace(page, text=page.text.replace(notice, ""))]):
        assert not any(item["kind"] == "selection_criteria" for item in
                       build_evidence_packet(row, sources, None, RecordAuditConfig()))
    assert not scan(separated.replace("remaining 9", "remaining 14"))[2]
    assert not scan(separated.replace("first 15 eligible", "first 10 eligible"))[2]
    assert not scan(separated.replace(notice, ""))[2]


@pytest.mark.parametrize("caveat", [
    "On-campus attendance is only available on day one.",
    "In person for the opening day only.",
    "The campus option is conditional on a separate minimum number of students.",
    "The classroom option requires an extra fee.",
    "Only the opening lecture is on site.",
    "The second week is online.",
    "Additional course dates: 23 – 27 August 2027.",
    "Registration deadline: 11 April 2027.",
    "Discounted rate: 250€.",
])
def test_a_second_format_does_not_override_a_conflicting_condition(caveat):
    assert not scan(HYBRID.replace("geosciences.", "geosciences. " + caveat))[2]


def test_two_periods_and_separate_materials_charge_never_use_the_outer_window_or_cheapest_amount():
    sheet = (SHEET.replace("7 – 11 June 2027", "1st Session: 7 – 10 June 2027 2nd Session: 14 – 17 June 2027")
             .replace("The Summer School will be activated", "Each session of the Summer School will be activated")
             .replace("participants is set", "participants for each session is set")
             .replace("500€", "500€ Other costs: 100€ for didactic materials"))
    row, _, tier = scan(sheet)
    assert row.duration_days == 4 and [s.duration_days for s in row.sessions] == [4, 4]
    assert tier == "self-funded" and row.fee_eur == 600 and "100€" in row.fee_evidence
    assert not scan(sheet.replace("100€", "110€"))[2]
    assert not scan(sheet.replace("100€", "130€", 1))[2]
    assert not scan(sheet.replace("14 – 17", "9 – 12"))[2]


@pytest.mark.parametrize("change", [
    ("The Summer School will be held", "Previously the Summer School was held"),
    ("The Summer School will be held", "The library will be held"),
    ("The maximum", "The programme is remote. The maximum"),
    ("Aim</h3>", "Aim</h3>Distance learning is also available."),
    ("Aim</h3>", "Aim</h3>Students may also attend online."),
    ("Aim</h3>", "Aim</h3>Hybrid teaching."),
    ("Aim</h3>", "Aim</h3>The course was canceled."),
    ("Aim</h3>", "Aim</h3>Registration closed."),
    ("Aim</h3>", "Aim</h3>Other costs: 150€."),
    ("Aim</h3>", "Aim</h3>New deadline: 10 May 2027."),
    ("Aim</h3>", "Aim</h3>Additional cohort 12 – 15 June 2027."),
    ("Aim</h3>", "Aim</h3>Prior programme 2026."),
    ("Tuition fees: 500€", "Tuition fees: 200€"),
    ("9 April 2027", "9 August 2027"),
    ("at least 5", "at least 31"),
    ('href="/guide"', 'href="https://other.example.edu/guide"'),
    ("Admission Requirements", "Suggested reading"),
    ("<p>The Summer School will be held", "<p hidden>The Summer School will be held"),
])
def test_ambiguous_or_missing_evidence_does_not_unlock_a_venue(change):
    assert change[0] in SHEET
    assert not scan(SHEET.replace(*change))[2]


def test_stale_or_unregistered_sheets_are_not_admitted():
    assert not scan(stale=True)[2]
    assert not scan(source=replace(SOURCE, programme_key=""))[2]
