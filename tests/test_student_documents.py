from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.application_conditions import application_conditions
from research_school_radar.application_pay import payment_note
from research_school_radar.evidence import evidence_url
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space

DAY = date(2026, 12, 30)
BASE = "https://example.edu/summer"
CLOCK = "Wednesday, January 20th at 11:59 p.m. ET."
DATES = "The Summer 2027 program will run from Monday, May 24 to Friday, July 30, 2027."
NAME = "Lab Summer Undergraduate Research Program"
LAB = {
    "": f"{NAME} A Research Experience for Undergraduates. {DATES} "
        "This Research Experience for Undergraduates in Robotics is an opportunity for undergraduate students "
        "to spend a summer with us at Example University in Dayton. Students work on research projects.",
    "application": f"Application Apply now for the Summer 2027 program. We are accepting applications through {CLOCK}",
    "programme": f"FAQ Frequently Asked Questions about the {NAME} {DATES} "
        "You are currently an undergraduate student at an eligible university. You will graduate after summer. "
        "You will be at least 18. High school students are not eligible. If you are on a student visa "
        "check with your university before the program starts. "
        f"The deadline to apply for the Summer 2027 program will be {CLOCK} "
        "Yes, students will receive a stipend, travel support, and a food allowance. "
        "All LAB students will live in on-campus apartments. The program will reserve and pay for the housing directly.",
}
INTERNSHIP = {
    "": "Summer Internship Programme The Institute of Geology’s Summer Internship Programme aims to provide "
        "undergraduate interns with research experience over the summer by working on projects supervised by "
        "a member of the Institute. It is expected that the internships will normally be carried out in person "
        "at the Institute. The application is now open!",
    "application": "How to Apply Applications will be submitted via this online form. "
        "You will be required to prove that you hold the right to work in the UK via a relevant immigration "
        "status to be eligible for this internship. Your referee must submit a letter by Friday, 12 February 2027. "
        "The deadline for submitting the applications is Friday, 26 February 2027 by 23:59 (GMT).",
    "programme": "Eligibility FAQ Our Summer Internship Programme offers research experience. "
        "The internships are targeted at students: who are students at any UK University. "
        "who will have completed three years of their integrated masters course. "
        "Duration The full 8-week period: Monday, 05 July 2027 – Friday, 27 August 2027 "
        "Can I gain experience before applying for PhD positions?",
    "support": "Pay The successful candidates will be paid a National Living Wage, plus holiday pay "
        "for the 8-week duration of the projects. Accommodation Further details will be available.",
}


def documents(bodies):
    roles = {role: BASE + "/" + role for role in bodies if role}
    source = Source("Example University", BASE, "1", "UK", "research_training_provider",
                    programme_key="example", health_id="example", follow_links=False, evidence_urls=roles)
    nav = ''.join(f'<a href="{url}">{role}</a>' for role, url in roles.items())
    pages = []
    for role, body in bodies.items():
        page_source = replace(source, registry_id=BASE, url=roles[role], notes="Linked from " + BASE) if role else source
        heading = role or ("Summer Internship Programme" if "Internship" in body else NAME)
        html = f"<nav>{nav}</nav><main>{body}</main>"
        text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
        pages.append(Page(page_source.url, heading + " | Research Institute", text, html, page_source, DAY))
    return pages


def eligible(pages, day=DAY):
    with evaluation_date(day):
        rows = extract_with_programme_evidence(pages, {})
        return [r for r in rows if public_tier(apply_hard_filters(r, {}))]


def test_matching_faq_and_clock_support_yearless_student_cutoff():
    home, call, faq = documents(LAB)
    row, = eligible([faq, home, call])
    assert row.deadline == date(2027, 1, 20) and CLOCK[:-1] in row.deadline_evidence
    assert "Summer 2027" in row.deadline_evidence
    assert evidence_url(row, "deadline") == call.url and row.application_link == call.url
    assert row.eligibility in faq.text and evidence_url(row, "eligibility") == faq.url
    assert row.mode_evidence in faq.text and evidence_url(row, "mode") == faq.url
    assert financial_terms(row).accommodation == "covered" and row.fee_eur is None
    assert not eligible([home, call, faq], date(2027, 1, 21))


def test_separate_supervised_internship_calendar_work_authorization_and_pay():
    pages = documents(INTERNSHIP)
    row, = eligible(pages)
    assert row.deadline == date(2027, 2, 26) and row.duration_days == 54
    assert evidence_url(row, "duration") == pages[2].url
    assert evidence_url(row, "funding") == pages[3].url
    assert "integrated masters" in row.eligibility and financial_terms(row).accommodation == "unknown"
    with evaluation_date(DAY):
        conditions = application_conditions(row)
        assert conditions.access == ("uk_work_authorization",)
        assert conditions.scope_url == pages[1].url and "英国" in conditions.access_note[1]
        assert "假期工资" in payment_note(row)[1]


@pytest.mark.parametrize("source,role,old,new", [
    (LAB, "programme", "January 20th", "January 21st"),
    (LAB, "programme", "11:59", "11:50"),
    (LAB, "programme", "July 30", "July 23"),
    (LAB, "programme", "Yes, students", "Only a few students"),
    (LAB, "programme", "FAQ", "FAQ All travel is at your own expense."),
    (LAB, "programme", "FAQ", "FAQ Students pay for their own housing."),
    (INTERNSHIP, "programme", "FAQ", "FAQ The deadline for submitting the applications is Monday, 1 March 2027 by 23:59 (GMT)."),
    (INTERNSHIP, "support", "Pay ", "Eligibility for wages is limited to local students. Pay "),
    (LAB, "application", "Apply now", "Closed. Apply now"),
    (INTERNSHIP, "application", "Friday, 26", "Tuesday, 26"),
    (INTERNSHIP, "application", "right to work", "right to study"),
    (INTERNSHIP, "programme", "FAQ", "FAQ Apply for PhD positions."),
    (INTERNSHIP, "support", "8-week", "5-week"),
    (INTERNSHIP, "support", "Pay ", "Tuition fees apply. Pay "),
    (INTERNSHIP, "", "in person", "fully online"),
])
def test_contradictory_or_incomplete_student_documents_stay_out(source, role, old, new):
    assert old in source[role]
    assert not eligible(documents({**source, role: source[role].replace(old, new)}))


def test_missing_stale_unlinked_and_unrelated_documents_cannot_fill_a_gap():
    home, call, faq = documents(LAB)
    assert not eligible([home, call])
    assert not eligible([home, call, replace(faq, stale_if_error=True)])
    assert not eligible([replace(home, html=home.html.replace(faq.url, "/other")), call, faq])
    assert not eligible([home, call, replace(faq, title="FAQ | Other institute")])
    assert not eligible([home, replace(call, title="Winter School | Research Institute"), faq])
    assert not eligible([home, replace(call, html="<aside>Applications closed.</aside>" + call.html), faq])
