from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_tracks import application_tracks
from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.models import Page, Source


SCHOOL = "Highlands Summer School"
URL = "https://science.example.edu/how-to-apply/"
HEADER = f"""<main><h3>How to Apply</h3><p>The {SCHOOL} welcomes applications from students.</p>
<p>Opening &amp; Closing Dates 2028 Call</p><ul><li>The portal opens for applications on 1 December 2027</li>
<li>Applications must be submitted in the online system by 10 January 2028 at 5 pm</li></ul>"""
A = """<h3>Mountain Track — Am I eligible?</h3><p>Applicants must be enrolled in a master's programme.</p>
<p>The Mountain Track requires at least 2 months of lab experience.</p>
<p>Full attendance is a firm requirement: 4 July – 5 August 2028.</p>"""
B = """<h3>Coastal Track — Am I eligible?</h3><p>Coastal Track is open only to students in the following countries.</p>
<p>Students must be enrolled when the program starts.</p><p>Prior laboratory experience is not required.</p>
<p>Full attendance is a firm requirement: 18 June – 5 August 2028.</p>"""
LINKS = """<h3>Application Procedure</h3><p>Key dates Applications open: 1 December 2027 Deadline: 10 January 2028
Mountain Track start: 4 July 2028 Coastal Track start: 18 June 2028 Program ends: 5 August 2028</p>
<h4>Coastal Track Application Link</h4><p>Apply directly: <a href="/coast/">Coastal Track Link</a></p>
<h4>Mountain Track Application Link</h4><p>Apply online: <a href="/mountains/">Mountain Track Link</a></p></main>"""
HTML = HEADER + A + B + LINKS


def page(html=HTML):
    source = Source("Discovery", URL, "discovery", "global", "search_result")
    return prepare_discovery_page(Page(URL, "", "", html, source, date(2027, 12, 9)))


@pytest.mark.parametrize("html", [HTML, HEADER + B + A + LINKS])
def test_sibling_calls_use_local_attendance_criteria_and_named_forms_regardless_of_order(html):
    child = page(html)
    tracks = {t.name: t for t in application_tracks(child, SCHOOL)}
    mountain, coast = tracks["Mountain Track"], tracks["Coastal Track"]
    assert mountain.start_date == date(2028, 7, 4) and coast.start_date == date(2028, 6, 18)
    assert mountain.end_date == coast.end_date == date(2028, 8, 5)
    assert mountain.deadline == coast.deadline == date(2028, 1, 10)
    assert "5 pm" in mountain.deadline_evidence and mountain.opening_date == date(2027, 12, 1)
    assert "2 months" in mountain.eligibility and "countries" not in mountain.eligibility
    assert "countries" in coast.eligibility and "not required" in coast.eligibility
    assert "2 months" not in coast.eligibility
    assert mountain.application_url == "https://science.example.edu/mountains/"
    assert coast.application_url == "https://science.example.edu/coast/"
    for t in tracks.values():
        assert t.name in t.application_evidence and len(t.application_evidence) >= 20
        positions = [child.text.index(q) for q in t.eligibility_evidence]
        assert positions == sorted(positions)
        assert all(q and q in child.text for q in (t.duration_evidence, t.application_evidence, t.deadline_evidence,
                                                   t.opening_evidence, *t.eligibility_evidence))


def test_country_scope_retains_source_wording_and_documents_are_not_admission_terms():
    document = "<h4>What documents do I need?</h4><p>Attach your CV Prior laboratory experience is not required.</p>"
    html = HTML.replace(B, B + document).replace("in the following countries", "in , one of the following countries")
    child = page(html)
    _, coast = application_tracks(child, SCHOOL + " 2028")
    assert "one of the countries listed on the application page." in coast.eligibility
    assert "in , one of the following countries" in coast.eligibility_evidence[0]
    assert coast.eligibility.count("Prior laboratory experience") == 1 and "Attach" not in coast.eligibility


@pytest.mark.parametrize("before,after", [
    (SCHOOL, "Another Summer School"), ("2028 Call", "2029 Call"), ("2028 Call", "2028 Call and 2027 Call"),
    ("1 December 2027</li>", "1 March 2028</li>"), ("open: 1 December", "open: 3 December"),
    ("10 January 2028 at", "10 February 2028 at"), ("Deadline: 10 January", "Deadline: 11 January"),
    ("start: 4 July", "start: 5 July"), ("ends: 5 August", "ends: 6 August"),
    ("18 June – 5 August 2028", "18 June – 5 August 2029"),
    ("4 July – 5 August 2028", "4 July – 5 August 2028 or 7 August – 10 August 2028"),
    ("4 July – 5 August 2028", "arrival dates to follow"), ("Full attendance", "Optional attendance"),
    ("Coastal Track —", "Mountain Track —"), (B, B + B), (B, ""), (B, "<h3>Second school</h3>" + B),
    (B, B + "<p>Application deadline: 3 January 2028</p>"),
    (B, B + "<p>Applications open: 1 December 2027</p>"),
    (B, B + "<p>Applications close: 10 January 2028</p>"),
    ("Mountain Track Link", "Coastal Track Link"), ("Mountain Track Application Link", "Unrelated Application Link"),
    ("/coast/", "/mountains/"), ("/coast/", "javascript:void(0)"), ("/coast/", "https://user@host.tld/app/"),
    ("/coast/", "https://[invalid"), ('<a href="/coast/"', '<a hidden href="/coast/"'),
    ("/coast/", "/year/2026/coast/"), ("<h3>Application Procedure", "<h3>Global Fee Policy"),
    ("/coast/", "https://127.0.0.1/app/"), ("start: 4 July 2028", "start: TBD"),
    ("2028 Call", "2028 Call for the River Winter School"),
    ("Coastal Track Link</a>", 'Coastal Track Link</a><a href="/more/">Coastal Track Link</a>'),
    ("Mountain Track Application Link", "Coastal Track Application Link"),
    ("<p>Full attendance", "<p hidden>Full attendance"),
    ("Deadline: 10 January 2028", "Deadline: TBA"),
    ("Apply directly:", "Apply to Mountain Track:"),
    ("Key dates", "Full attendance is a firm requirement: 4 July – 5 August 2028."),
])
def test_mixed_or_ambiguous_evidence_never_returns_a_partial_track(before, after):
    assert before in HTML
    assert application_tracks(page(HTML.replace(before, after)), SCHOOL) == ()


def test_markup_or_unrelated_title_cannot_substitute_for_visible_official_evidence():
    child = page()
    assert not application_tracks(replace(child, stale_if_error=True), SCHOOL)
    assert not application_tracks(replace(child, text=child.text.replace("Mountain Track Link", "")), SCHOOL)
    assert not application_tracks(child, "Summer School")
    assert not application_tracks(child, SCHOOL + " 2029")
