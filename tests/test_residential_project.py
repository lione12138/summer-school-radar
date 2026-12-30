"""Cross-check the official REU project with its award link and housing arrangements."""
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.models import Page, Source
from research_school_radar.registered_call import labelled_call
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 30)
LINK = "https://etap.nsf.gov/award/6543/opportunity/321"
TITLE = "NSF-REU (Research Experiences for Undergraduates)"
BODY = f"""<main><h1>{TITLE}</h1><h2>Summer 2027 program</h2>
<p>Program dates: May 27 to July 22, 2027</p>
<p>Application deadline: March 12, 2027</p>
<p>This REU site in Plant Science is located at Example Community College (ECC) in New York, NY,
as part of Example University.</p>
<ul><li>A fully mentored research project from May 27 until July 22, 2027.</li>
<li>Stipend of $5,600.</li><li>Off-campus housing arranged by the program.</li>
<li>Reimbursement for travel to and from the REU site (for qualifying students, up to $400).</li></ul>
<a href="{LINK}">Apply for the Summer 2027 Program</a></main>"""


def page(body=BODY):
    source = Source("Campus REU", "https://research.example.edu/call", "1", "North America",
                    "research_training_provider", programme_key="test-reu", follow_links=False)
    text = clean_space(BeautifulSoup(body, "html.parser").get_text(" "))
    return Page(source.url, TITLE, text, body, source, DAY)


def test_mentored_project_uses_official_dates_and_keeps_housing_separate_from_support():
    p = page()
    c = extract_candidate(p, {}, as_of=DAY)
    assert c.mode == "in-person" and c.location == "New York, NY"
    assert c.organizer == "Example Community College" and "Plant Science" in c.title
    assert c.application_link == LINK and c.deadline == date(2027, 3, 12)
    assert c.mode_evidence in p.text and "Off-campus housing" in c.mode_evidence
    assert c.evidence_excerpts["mode"] == c.mode_evidence
    assert c.funding_evidence == "Stipend of $5,600." and not c.fee


@pytest.mark.parametrize("before,after", [
    ("July 22, 2027.</li>", "July 23, 2027.</li>"),
    ("Off-campus housing arranged", "Off-campus housing not arranged"),
    ("Reimbursement for travel", "No reimbursement for travel"),
    ("<ul>", "<p>Remote participation allowed.</p><ul>"),
    ("<ul>", "<p>This REU site in Science is located at Example University in Albany, NY.</p><ul>"),
    ("<ul>", "<p>Other awards available.</p><ul><li>Optional project.</li>"),
    ("</ul>", "</ul><p>Participants are not required to attend.</p>"),
    ("</li><li>Off-campus", "</li></ul><ul><li>Off-campus"),
])
def test_ambiguous_or_incomplete_logistics_do_not_set_attendance(before, after):
    assert before in BODY
    assert "attendance_quote" not in labelled_call(page(BODY.replace(before, after)))


@pytest.mark.parametrize("before,after", [
    ("the Summer 2027", "the Summer 2026"), ("<a href", '<a aria-disabled="true" href'),
    ("etap.nsf.gov", "etap.nsf.gov.example.org"), (LINK, LINK + "?other=1"),
    ("</main>", f'<a href="{LINK}1">Apply for the Summer 2027 Program</a></main>'),
])
def test_ambiguous_or_unsafe_application_does_not_bind_the_project(before, after):
    fields = labelled_call(page(BODY.replace(before, after)))
    assert "application_link" not in fields and "attendance_quote" not in fields
