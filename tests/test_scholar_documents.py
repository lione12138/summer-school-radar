"""An official guide, calendar, eligibility and costs have distinct roles."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, deterministic_record_issues
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml


PROFILE = load_yaml(Path("config/profile.yaml"))
DAY = date(2026, 12, 28)
BASE = "https://scholars.example.ac.uk/programme"
ROOT = BASE + "/applying"
ROLES = {"application": BASE + "/eligibility", "programme": BASE, "support": BASE + "/coverage"}
NAME = "University of Lakes Summer Scholars Programme"
HEADINGS = ["Guide to applying", "Eligibility", "The Lakes Programme", "What's Included"]
GUIDE = """Applications for the 2027 cohort are now open.
Choose an academic at the University of Lakes who has agreed to support your application and host you in their lab.
Applications are invalid if the supervisor has not agreed to support the applicant.
Applying Submit your <a href="https://lakes.eu.qualtrics.com/jfe/form/SV_EXAMPLE">application form</a> .
Application deadline: 01 February 2027, 23:59 GMT
Provide the 'Reference request' form submitted by the applicant's referee (deadline 5th February 2027)
the 'Project supervisor support' form submitted by the applicant's proposed Project Supervisor (deadline 5th February 2027)"""
RULES = """The aim of the Summer Scholars Programme in Lakes is to train undergraduates in physics.
Applicants must be undergraduates: enrolled in colleges or universities in Europe and studying for a science degree.
Applicants must not: be in their first or final year. Applicants must also:
have secured the support of a Project Supervisor. English is required and
applicants must be able to attend the full programme, including the symposium. Confirm study location.
Eligible students must attend a college or university in a country that is participating in the Bologna Process."""
DATES = """The Lakes Summer Scholars Programme offers undergraduate students in Europe an eight week
research project within one of the laboratories at the University of Lakes.
2027 Lakes SSP Dates: 5 July (arrive 4 July) - 27 August
Accommodation will be provided at a Lakes college; scholars will live together at the college throughout the programme.
The symposium will take place immediately following the summer programme, from 1 - 4 September 2027 .
Scholars from other institutions will join us. The symposium will take place in Lakes College.
Attendance at the Annual Symposium is obligatory for those accepting a place on the Summer Scholars Programme."""
SUPPORT = """Accommodation All Summer Scholars will be housed in a Lakes college, free of charge.
Financial award Summer Scholars at the University of Lakes will receive a stipend in line with the national minimum wage requirements.
Laboratory expenses Your research lab will be allocated £600 to contribute to laboratory expenses.
Travel Scholars not normally resident in Lakes will be able to claim up to £240 towards the cost of travel from their home to Lakes.
Receipts and reimbursement claim forms will need to be provided."""


def _documents(*, edit=None):
    source = Source(NAME, ROOT, "1", "UK", "research_training_provider", health_id="lakes-summer",
                    programme_key="lakes-summer", follow_links=False, evidence_urls=ROLES.copy())
    pages = []
    for i, (url, heading, body) in enumerate(zip([ROOT, *ROLES.values()], HEADINGS, (GUIDE, RULES, DATES, SUPPORT))):
        title = heading + " | Summer Scholars Programme"
        nav = "".join(f'<a href="{link}">{label}</a>' for link, label in zip([ROOT, *ROLES.values()], HEADINGS))
        html = f"<title>{title}</title><nav>{nav}</nav><main><h1>{heading}</h1>{body}</main>"
        if edit and i == edit[0]:
            assert edit[1] in html
            html = html.replace(edit[1], edit[2], 1)
        text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
        owner = source if i == 0 else replace(source, url=url, registry_id=source.source_id, health_id="",
                                             notes="Linked from " + ROOT, follow_links=True)
        pages.append(Page(url, title, text, html, owner, DAY))
    return pages


def test_linked_scholars_keep_staff_deadlines_and_laboratory_funds_out_of_student_fields():
    pages = _documents()
    with evaluation_date(DAY):
        skips = {}
        row, = extract_with_programme_evidence(pages, PROFILE, skips)
        assert row.identity_key == "lakes-summer:2027" and not skips
        assert row.title == NAME and row.location == "Lakes" and row.mode == "in-person"
        assert row.start_date == date(2027, 7, 5) and row.end_date == date(2027, 8, 27)
        assert row.duration_days == 54 and not row.sessions
        assert "arrive 4 July" in row.duration_evidence and "1 - 4 September 2027" in row.duration_evidence
        assert "obligatory" in row.mode_evidence and "including the symposium" in row.eligibility
        assert row.deadline == date(2027, 2, 1) and "23:59 GMT" in row.deadline_evidence
        assert row.application_link == ROOT and row.deadline_status == "open"
        assert row.fee_eur is None and not row.fee and "£600" not in row.funding_evidence
        assert "stipend" in row.funding_evidence and "£240" in row.funding_scope
        terms = financial_terms(row)
        assert terms.accommodation == "covered" and terms.travel_support == "conditional"
        assert terms.meals == "unknown" and terms.support_status == "offered"
        assert "free college housing" in row.financial_summary and "up to £240" in row.financial_summary
        assert "凭票报销" in financial_summary_zh(row) and "£600" not in financial_summary_zh(row)
        assert public_tier(apply_hard_filters(row, PROFILE)) == "funded"
        assert not deterministic_record_issues(row)
        packet = build_evidence_packet(row, pages, [], RecordAuditConfig())
        for field, index in (("duration_evidence", 2), ("mode_evidence", 2), ("funding_evidence", 3),
                             ("funding_scope", 3), ("eligibility", 1), ("deadline_evidence", 0)):
            doc = pages[index]
            assert row.evidence_sources[field] == doc.url
            assert getattr(row, field) in doc.text
            assert any(getattr(row, field) in s["text"] and s["source_url"] == doc.url for s in packet)
    with evaluation_date(date(2027, 2, 2)):
        row, = extract_with_programme_evidence(pages, PROFILE)
        assert row.deadline_status == "closed"
        assert not public_tier(apply_hard_filters(row, PROFILE))


@pytest.mark.parametrize("index", range(4))
def test_all_four_documents_must_be_registered_fresh_and_from_one_programme(index):
    pages = _documents()
    doc = pages[index]
    with evaluation_date(DAY):
        assert not extract_with_programme_evidence(pages + [doc], PROFILE)
        assert not extract_with_programme_evidence(pages[:index] + pages[index+1:], PROFILE)
        for broken in (replace(doc, stale_if_error=True), replace(doc, url="https://other.example.edu/page"),
                       replace(doc, source=replace(doc.source, programme_key="other")),
                       replace(doc, source=replace(doc.source, enabled=False))):
            pages[index] = broken
            assert not extract_with_programme_evidence(pages, PROFILE)


@pytest.mark.parametrize("edit", [
    (0, "cohort are now open", "cohort are now closed"),
    (0, "2027 cohort", "2026 cohort"),
    (0, "01 February", "06 February"),
    (0, "5th February", "4th February"),
    (0, "5th February", "5th January"),
    (0, "23:59", "26:61"),
    (0, "https://lakes.eu.qualtrics.com", "http://lakes.eu.qualtrics.com"),
    (0, "https://lakes.eu.qualtrics.com", "https://other.example.com"),
    (0, "</main>", "Application deadline: 6 March 2027.</main>"),
    (1, "Bologna Process", "international network"),
    (1, "including the symposium", "except the symposium"),
    (1, "a Project Supervisor", "a research administrator"),
    (1, "</main>", "Previous rules for 2025.</main>"),
    (1, "<h1>Eligibility</h1>", "<nav><h1>Eligibility</h1></nav>"),
    (2, "5 July", "1 June"),
    (2, "27 August", "10 August"),
    (2, "arrive 4 July", "arrive 6 July"),
    (2, "an eight week", "a six week"),
    (2, "September 2027", "September 2026"),
    (2, "1 - 4 September", "1 - 4 August"),
    (2, "is obligatory", "is optional"),
    (2, "</main>", "Session 2: 8-18 September 2027.</main>"),
    (2, "5 July", "<span hidden>5 July</span>"),
    (3, "Your research lab", "Each student"),
    (3, "free of charge", "for a monthly fee"),
    (3, "£240", "£0"),
    (3, "£240", "£24,0"),
    (3, "resident in Lakes", "resident in London"),
    (3, "£600", "£0"),
    (3, "will receive a stipend", "may receive a stipend"),
    (3, "</main>", "The grant is limited to five people.</main>"),
    (3, "</main>", "Two scholarships will be available.</main>"),
    (3, "</main>", "Housing cannot be guaranteed.</main>"),
    (3, "</main>", "Pay an additional £200.</main>"),
    (3, "</main>", "Benefits are subject to approval.</main>"),
    (3, "</main>", "Tuition is payable separately.</main>"),
    (3, ROOT, "https://other.example.edu/page"),
])
def test_conflicting_schedule_award_controls_or_admission_rules_never_join(edit):
    with evaluation_date(DAY):
        assert not extract_with_programme_evidence(_documents(edit=edit), PROFILE)
