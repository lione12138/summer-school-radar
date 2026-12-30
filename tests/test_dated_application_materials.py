"""Dated instructions are evidence, not an alternative source of edition dates."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.application_brief import application_brief
from research_school_radar.application_documents import MATERIALS, attach_document_requirements
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.record_audit import RecordAuditConfig, _missing_applicant_proof, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_evidence import _official_evidence
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 29)
HOME = "https://research.example.edu/program/"
TITLE = "Summer Research School 2027"
FORM = (
    "<h4>Application</h4><p>The application deadline has been extended to Saturday, March 20 th , 2027</p>"
    "<p>You will need to fill out the online application form (click APPLY NOW ) . "
    "Please prepare and upload the following documents to complete your application:</p>"
    "<ul><li>Latest academic transcript issued by the home institution</li><li>A personal statement explaining "
    "your academic background and why you are interested in joining the selected research project(s)</li>"
    "<li>Resume</li><li>One recommendation letter</li><li>Copy of Passport Data Page</li>"
    "<li>Provisional Acceptance Form (only if your proposed supervisor is not shown in the "
    "Project &amp; Supervisor page, click HERE to download the file）</li></ul>"
    "<p>Please be sure all your documents have been submitted by the deadline.</p><h4>Contact</h4>"
)
FAQ = (
    "<p>9. When is the application deadline?</p>"
    "<p>The application deadline for the 2027 program is February 4, 2027. Applications must be submitted "
    "by 11:59 pm EST on February 4, but recommenders may submit their letters through February 9. "
    'Click <a href="apply-now/">here</a> to read more about application submission.</p>'
    "<p>10. Can I apply outside ETAP?</p>"
)
EMAIL = (
    "<p>Applications have to be sent by email ( This email address is being protected from spambots. "
    "You need JavaScript enabled to view it. ) by February 12, 2027 , and should include:</p>"
    "<p>a) an abstract of the paper that will be presented (up to 500 words); "
    "b) a summary of the PhD thesis project or current research (up to 3 pages); "
    "c) a brief CV (one page).</p>"
)


@pytest.fixture(autouse=True)
def current_call():
    with evaluation_date(DAY):
        yield


def page(body):
    source = Source("Example", HOME, "1", "Europe", "research_training_provider", programme_key="summer",
                    health_id="summer", follow_links=False)
    html = (f"<main><h1>{TITLE}</h1><p>June 14–25, 2027, Berlin, Germany. "
            f"This is an in-person summer school.</p>{body}</main>")
    return Page(HOME, TITLE, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, source, DAY)


@pytest.mark.parametrize("body,day", [(FORM, date(2027, 3, 20)), (FAQ, date(2027, 2, 4)), (EMAIL, date(2027, 2, 12))])
def test_complete_dated_request_survives_audit_and_round_trip(body, day):
    root = page(body)
    row, = extract_with_programme_evidence([root], {})
    assert row.deadline == day
    row = candidate_from_mapping(candidate_to_dict(row))
    quote = row.evidence_excerpts[MATERIALS]
    assert root.text.count(quote) == 1
    assert _official_evidence(row)[MATERIALS]["url"] == HOME
    packet = build_evidence_packet(row, [root], [], RecordAuditConfig())
    assert [entry["text"] for entry in packet if entry["kind"] == MATERIALS] == [quote]
    assert not _missing_applicant_proof(row, packet)
    notes = {n["key"]: n for n in application_brief(row)}
    if body == FORM:
        assert "仅" in notes["documents"]["zh"] and "unlisted supervisor" in notes["documents"]["en"]
        assert notes["references"]["zh"] == "1 封推荐信"
    elif body == FAQ:
        assert "February 9" in notes["references"]["en"] and "2 月 4 日 23:59" in notes["references"]["zh"]
        assert "documents" not in notes
    else:
        assert "500 词" in notes["documents"]["zh"] and "3 页" in notes["documents"]["zh"]
        assert "one-page CV" in notes["documents"]["en"] and "references" not in notes
    assert MATERIALS not in _official_evidence(replace(row, deadline=date(2027, 2, 13)))


@pytest.mark.parametrize("clock,time", [("12:05 am", "00:05"), ("12:01 pm", "12:01")])
def test_recommender_extension_never_moves_the_application_clock(clock, time):
    row, = extract_with_programme_evidence([page(FAQ.replace("11:59 pm", clock))], {})
    notes = {n["key"]: n for n in application_brief(row)}
    assert time in notes["references"]["zh"] and row.deadline == date(2027, 2, 4)


@pytest.mark.parametrize("original,altered", [
    (FAQ, FAQ.replace("February 9", "February 2")),
    (FAQ, FAQ.replace("February 9", "February 31")),
    (FAQ, FAQ.replace("11:59 pm", "13:59 pm")),
    (FAQ, FAQ.replace("EST on February 4", "EST on February 7")),
    (FAQ, FAQ.replace("February 4, 2027", "February 4, 2026")),
    (FAQ, FAQ + "<p>Application deadline: February 11, 2027</p>"),
    (FAQ, FAQ + FAQ),
    (FAQ, "<h2>Grant applications</h2>" + FAQ),
    (FORM, FORM.replace("only if", "unless")),
    (FORM, FORM.replace("Saturday", "Friday")),
    (FORM, FORM.replace("Resume", "Optional resume")),
    (FORM, FORM.replace("<li>Resume</li>", "")),
    (EMAIL, EMAIL.replace("3 pages", "3 pages or 5 slides")),
    (EMAIL, EMAIL + "<p>July 7–30, 2027</p>"),
    (EMAIL, EMAIL + "<p>Exceptions apply to returning applicants.</p>"),
    (EMAIL, "<aside>" + EMAIL + "</aside>"),
])
def test_conflicting_or_partial_instructions_do_not_attach(original, altered):
    row, = extract_with_programme_evidence([page(original)], {})
    row = replace(row, evidence_excerpts={}, evidence_sources={})
    attach_document_requirements(row, [page(altered)])
    assert MATERIALS not in row.evidence_excerpts
