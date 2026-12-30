from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import _extract_mode, extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import fee_options, financial_terms
from research_school_radar.location_extraction import _html_label_value
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 30)
PROFILE = {"hard_filters": {"minimum_duration_days": 4},
           "financial_access": {"approximate_currency_to_eur": {"EUR": 1}}}
URL = "https://research.example.edu/winter-school/"
FORM_URL = URL + "application/"
SCHOOL = "Astronomy Data Analysis Winter School (Lab’27)"
SOURCE = Source("Institute", URL, "1", "Western Asia", "research_training_provider",
                programme_key="winter", health_id="winter", follow_links=False, evidence_urls={"application": FORM_URL})
ROOT = f"""
<h1>{SCHOOL}</h1>
Our Astronomy Data Analysis Winter School, to be held on 18 – 22 January 2027.
Application Requirements: Strong background in physics.
F2F applicants are required to submit their academic transcript(s) F2F participation is limited to 50 people
Deadline for Applications: 7 January 2027 Application Form can be found <a href="{FORM_URL}">here</a>.
You may apply for either face-to-face (F2F) or online participation via Zoom.
There is no registration or participation fee for the Lab’27 Winter School.
Selection results are expected to be announced on 12 January 2027.
Accommodation support will be provided to all selected F2F participants.
Travel support (only bus and train tickets within Türkiye) will be provided to selected F2F participants.
International F2F applicants are welcome. If selected, they will receive free accommodation;
however, international participants must cover their own travel expenses.
"""
FORM = f"""
<h1>{SCHOOL}</h1>
January 18 – 22, 2027, University Campus, Science Institute, Kocaeli – TÜRKİYE
<form><label><input type="radio" name="mode">Face to Face (Prerequisites needed)</label>
<label><input type="radio" name="mode">Online via Zoom</label><button type="submit">Submit</button></form>
"""


def page(html, source=SOURCE, title=SCHOOL):
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(source.url, title, text, html, source, DAY)


def joined(body=ROOT, form=FORM, *, stale=False):
    child = replace(SOURCE, url=FORM_URL, registry_id=URL, notes=f"Linked from {URL}")
    pages = [page(body)]
    if form:
        pages.append(replace(page(form, child), stale_if_error=stale))
    with evaluation_date(DAY):
        row, = extract_with_programme_evidence(pages, PROFILE)
        return apply_hard_filters(row, PROFILE)


def test_application_can_confirm_venue_but_not_extend_support_to_remote_attendees():
    row = joined()
    assert not row.failed_hard_conditions
    assert row.deadline == date(2027, 1, 7) and row.deadline_status == "open"
    assert row.mode == "hybrid" and row.mode_evidence in ROOT
    assert row.application_link == row.evidence_sources["location"] == FORM_URL
    assert row.location.endswith("Kocaeli – TÜRKİYE") and row.evidence_excerpts["location"] in FORM
    assert row.fee_eur == 0 and row.fee_evidence in ROOT
    assert "50 people" in row.eligibility and "transcript" in row.eligibility
    assert "background in physics" in row.eligibility
    assert "bus and train" in row.funding_scope and "their own travel" in row.funding_scope
    assert financial_terms(row).travel_support != "offered"


@pytest.mark.parametrize("form", [
    "", FORM.replace("2027", "2026"), FORM.replace("22,", "23,"),
    FORM.replace("Campus", "Webinar"), FORM.replace("Face to Face", "Remote"),
    FORM.replace('name="mode"', 'name="contact"', 1), FORM.replace('type="radio"', 'type="hidden"'),
    FORM.replace("<button", "<button disabled"), FORM + " Registration is closed.",
    FORM + " Applications will open tomorrow.", FORM + " Extra fees apply.",
])
def test_missing_or_unusable_form_cannot_confirm_physical_track(form):
    assert joined(form=form).failed_hard_conditions


def test_reject_stale_unlinked_or_conflicting_evidence():
    assert joined(stale=True).failed_hard_conditions
    assert joined(ROOT.replace(FORM_URL, URL)).failed_hard_conditions
    assert joined(ROOT + " F2F participation is limited to 20 people.").failed_hard_conditions
    assert joined(ROOT.replace("their own travel", "no travel")).failed_hard_conditions
    assert joined(ROOT + " F2F registration is closed.").failed_hard_conditions
    assert joined(ROOT.replace("for the Lab’27", "for the Lab’26")).failed_hard_conditions


@pytest.mark.parametrize("first,amount", [("08:40 – 08:50", 450), ("TBC", 550)])
def test_agenda_column_and_editor_note_do_not_override_course_facts(first, amount):
    title = "Winter School in Data Analysis 2027"
    fees = f"Academia €{amount} PhD Student €{amount} Industry €1000"
    agenda = f"""<table><tr><th>Time (Europe/Berlin)</th><th>Session</th><th>Location</th></tr>
    <tr><td>{first}</td><td>Introduction</td><td>Hall A</td></tr></table>"""
    assert not _html_label_value(agenda, ["Location"])
    note = "DELETE THIS TAB IF COURSE IS NOT HYBRID!!"
    assert _extract_mode(note + " Hybrid teaching on-site and online.") == "hybrid"
    body = f"""
    <h1>{title}</h1>{agenda}
    <p>On-site information. {note}</p>
    <p>Registration fees {fees}</p>
    <p>Limited financial assistance is provided by the Training Centre in the form of travel grants.
    Your place in the meeting is only confirmed by paying the registration fee.</p>
    <p>The selection results will be announced by email to all applicants.</p>
    <p>Date: 12 - 16 Apr 2027</p><p><b>Location:</b> EMBL Heidelberg</p>
    <p><b>Venue:</b> EMBL Advanced Training Centre</p>
    <p>Deadline(s): Application: 18 Jan 2027 Apply now</p>"""
    event = page(body, replace(SOURCE, evidence_urls={}, programme_key=""), title)
    row = extract_candidate(event, PROFILE, as_of=DAY)
    assert row.deadline_status == "open" and row.location == "EMBL Heidelberg"
    assert row.mode == "in-person" and "Heidelberg" in row.mode_evidence
    assert row.fee == fees and row.fee_eur == amount
    assert len(fee_options(row.fee)) == 3
    assert financial_terms(row).support_status == "conditional"
    assert "paying the registration fee" in row.funding_evidence
