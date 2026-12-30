from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.evidence import evidence_url
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 30)
HOST = "Graduate School of Science, The University of Lakes"
TITLE = "Summer Internship Program in Eastwood (LSIP Eastwood)"
ROOT = "https://lakes.example.edu/summer/"
LINKS = {"programme": ROOT + "program/", "application": ROOT + "apply/"}
SOURCE = Source(TITLE, ROOT, "1", "East Asia", "research_training_provider", follow_links=False,
                health_id="lakes", programme_key="lakes", evidence_urls=LINKS)
PROFILE = {"financial_access": {"approximate_currency_to_eur": {"JPY": 0.006}}}
HOME = """
LSIP Eastwood provides hands-on research internship opportunities in physics. It is a seven-week summer
program for academically motivated undergraduate students. It provides a scholarship.
All participants will be assigned to a laboratory and will conduct a research project
under the guidance of a faculty member.
Later degree applicants can separately obtain financial support of 180,000 yen per month for five years.
<a href="program/">Program</a> <a href="apply/">How to Apply</a>
"""
PROGRAM = """
2027 LSIP Eastwood will offer a program with this schedule (only Program B):
Program Period B June 21, 2027 - August 6, 2027 (47 days) Pre-Departure Online orientation
Participation Fee JPY 60,000 Note: This fee must be remitted by the designated date.
Please be advised that the fee is non-refundable once paid, regardless of the reason.
Eligibility Participants must be in their undergraduate program at an overseas college or university
throughout the entire duration and will not have completed their bachelor's (equivalent level) degree program.
Participants who are considering matriculating to graduate level study in Japan
Participants are required to participate in all activities including classes, laboratory work,
and special events organized by LSIP.
Financial Aid Lakes provides a LSIP scholarship and accommodation to participants.
LSIP scholarship amount JPY 100,000
Medical expenses not covered by the insurance policy are the student's responsibility.
LSIP Eastwood participants are to be housed in a designated accommodation by the Program.
They must check in one day before the program starts. Eastwood campus
January 13, 17:00 Application submission deadline
June 20 Arrive in Japan and check into the designated accommodation
June 21 Start of LSIP Eastwood 2027 August 6 End of LSIP Eastwood 2027
"""
APPLICATION = """
Applications for LSIP 2027 are now open. Apply through the LSIP online application system.
The application deadline is Wednesday, January 13, 2027 at 17:00 Japan time.
4. Application deadline Wednesday, January 13, 2027 at 17:00 Japan time
"""


def pages(home=HOME, programme=PROGRAM, application=APPLICATION):
    docs = []
    for role, heading, contents in [
        ("hub", TITLE, home), ("programme", "Program", programme), ("application", "How to Apply", application),
    ]:
        src = SOURCE if role == "hub" else replace(SOURCE, registry_id=ROOT, url=LINKS[role], notes=f"Linked from {ROOT}")
        html = f"<main>{contents}</main>"
        text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
        docs.append(Page(src.url, heading + "｜" + HOST, text, html, src, DAY))
    return docs


def rows(docs, day=DAY):
    with evaluation_date(day):
        return [apply_hard_filters(c, PROFILE) for c in extract_with_programme_evidence(docs, PROFILE)]


def test_separate_participant_fee_and_scholarship_from_later_degree_funding():
    docs = pages()
    row, = rows(docs)
    assert not row.failed_hard_conditions
    assert row.mode == "in-person" and row.location == "Eastwood, Japan"
    assert row.duration_days == 47 and row.start_date == date(2027, 6, 21)
    assert row.deadline == date(2027, 1, 13) and "17:00 Japan time" in row.deadline_evidence
    assert row.application_link == LINKS["application"]
    assert row.fee == "JPY 60,000" and row.fee_eur == 360
    assert "JPY 100,000" in row.funding_evidence and "180,000" not in row.funding_evidence
    assert financial_terms(row).accommodation == "covered"
    assert "overseas" in row.eligibility and "graduate level study" in row.eligibility
    by_url = {p.url: p.text for p in docs}
    for key in ("duration_evidence", "deadline_evidence", "mode_evidence", "fee_evidence",
                "funding_evidence", "eligibility", "summary"):
        assert getattr(row, key) in by_url[evidence_url(row, key)]
    assert rows(docs, date(2027, 1, 14))[0].deadline_status == "closed"


@pytest.mark.parametrize("docs", [
    pages()[:2],
    pages(home=HOME.replace("apply/", "elsewhere/")),
    pages(home=HOME.replace("seven-week", "nine-week")),
    pages(application=APPLICATION.replace("2027 are", "2028 are")),
    pages(application=APPLICATION.replace("17:00", "19:00", 1)),
    pages(application=APPLICATION + " Applications are closed."),
    pages(programme=PROGRAM.replace("47 days", "44 days")),
    pages(programme=PROGRAM.replace("only Program B", "Program A or B")),
    pages(programme=PROGRAM.replace("August 6 End", "August 5 End")),
    pages(programme=PROGRAM.replace("Arrive in Japan", "Participate from home")),
    pages(programme=PROGRAM.replace("are to be housed", "may be housed")),
    pages(programme=PROGRAM.replace("overseas", "local")),
    pages(programme=PROGRAM + " A second participation fee applies."),
    pages(programme=PROGRAM + " Scholarship funding is not guaranteed."),
    pages(programme=PROGRAM + " Accommodation is not covered."),
])
def test_incomplete_or_inconsistent_documents_cannot_form_a_record(docs):
    assert not rows(docs)


def test_cannot_borrow_unregistered_evidence():
    for position in range(3):
        docs = pages()
        docs[position] = replace(docs[position], stale_if_error=True)
        assert not rows(docs)
    docs = pages()
    docs[-1] = replace(docs[-1], source=replace(docs[-1].source, registry_id="different"))
    assert not rows(docs)
