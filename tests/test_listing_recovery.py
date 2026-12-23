"""Regression fixtures for real programme pages missed by the text prefilter."""
from dataclasses import replace
from datetime import date
import json
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar import cli
from research_school_radar.extract import extract_candidate
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.parse import candidate_links, looks_like_opportunity_page


TODAY = date(2026, 12, 23)
SAIFR = "https://www.ictp-saifr.org/"
CSHL = "https://meetings.cshl.edu/"


def page(url, html, name="Test Institute"):
    source = Source(name, url, "1", "global", "research_institute")
    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    return Page(url, "Event", text, html, source, TODAY)


def test_raw_scan_reaches_structured_school_even_without_generic_terms(tmp_path, monkeypatch):
    school = page("https://www.ggi.infn.it/single-school.php?id=570", """
        <p class="events">School</p><span class="date">01 Feb, 2027 - 12 Feb, 2027</span>
        <h1>SFT 2027 - Lectures on Statistical Field Theories</h1>
        <p class="notice">Application deadline: 15 Nov, 2026</p>
        <div id="pills-abstract">Postgraduate courses.</div>
    """, "GGI Statistical Field Theories")
    school.source.programme_key = "ggi-statistical-field-theories"
    monkeypatch.setattr(cli, "_load_sources", lambda path: [school.source])
    monkeypatch.setattr(cli, "collect_sources", lambda *args, **kwargs: ([school], []))
    cli.run_scan(Path("config"), tmp_path / "data", tmp_path / "reports", tmp_path / "site",
                 generate_site=False, update_readme_latest=False)
    manifest = json.loads((tmp_path / "data/latest_scan_manifest.json").read_text(encoding="utf-8"))
    assert manifest["source_health"][0]["extracted_records"] == 1
    assert not looks_like_opportunity_page(replace(school, url="https://example.org/single-school.php?id=570"))
    assert not looks_like_opportunity_page(replace(school, text=school.text + " PhD positions"))


def saifr_detail(code="smcmis2027"):
    return page(SAIFR + code + "/", f"""
        <div>Seminars on ecology and cosmology</div>
        <h1>ICTP-SAIFR School on Mathematical and Computational Modeling of the Immune System</h1>
        <h3>April 12 – 17, 2027</h3><h4>ICTP-SAIFR, São Paulo, Brazil</h4>
        <div class="tabcontent">
        <p>The school covers mathematical models. A subsequent workshop takes place April 20 – 24, 2027.</p>
        <p>The school is intended for final-year undergraduate students, graduate students and postdoctoral researchers.</p>
        <p>There is no registration fee and limited funds are available for travel and local expenses.</p>
        <h4>Click <a href="https://sis.ictp-saifr.org/login?redir=/applications/{code}">HERE</a> for online application</h4>
        <h4>Deadline: January 12, 2027</h4></div>
    """)


@pytest.mark.parametrize("workers", [1, 2])
def test_annual_listing_follows_subject_only_titles_in_school_section(monkeypatch, workers):
    listing = page(SAIFR + "2027-activities/", """
        <h3>São Paulo International Schools on Theoretical Physics</h3>
        <p><a href="/smcmis2027/">Mathematical and Computational Modeling of the Immune System</a></p>
        <p><a href="/sbd2027/">School on Brain Dynamics</a></p>
        <p><a href="https://example.org/no2027/">External</a></p>
        <h3>Programs and Workshops</h3><p><a href="/other2027/">Workshop on gravitational waves</a></p>
    """)
    assert candidate_links(listing) == [SAIFR + "smcmis2027/", SAIFR + "sbd2027/"]
    assert candidate_links(listing, limit=1) == [SAIFR + "smcmis2027/"]
    monkeypatch.setattr(cli, "fetch_source", lambda s: saifr_detail(s.url.split("/")[-2]))
    pages, errors = cli.collect_linked_opportunity_pages([listing], 8, max_workers=workers)
    assert not errors and len(pages) == 2
    candidate = extract_candidate(pages[0], {"preferred_topics": ["mathematical modeling", "ecology"]}, as_of=TODAY)
    assert "ecology" not in candidate.topic_keywords
    assert "final-year undergraduate" in candidate.eligibility
    assert (candidate.start_date, candidate.end_date) == (date(2027, 4, 12), date(2027, 4, 17))
    assert candidate.deadline == date(2027, 1, 12)
    assert candidate.application_link.endswith("/applications/smcmis2027")
    assert candidate.location == "São Paulo, Brazil"
    assert candidate.fee_eur == 0 and financial_terms(candidate).support_status == "conditional"
    assert "limited funds" in candidate.funding_evidence


def test_wrong_edition_form_and_workshop_are_not_schools():
    school = saifr_detail()
    for old, new in (("applications/smcmis2027", "applications/other2027"), ("School on", "Workshop on")):
        assert not looks_like_opportunity_page(page(school.url, school.html.replace(old, new)))


def test_saifr_opening_soon_never_claims_the_call_is_open():
    raw = saifr_detail("modests2027")
    html = raw.html.replace("ICTP-SAIFR School on Mathematical and Computational Modeling of the Immune System",
                            "MODEST-27 School")
    html = html.replace("for online application", "for online application (opening soon)")
    html = html.replace("sis.ictp-saifr.org", "example.org")
    candidate = extract_candidate(page(raw.url, html), {}, as_of=TODAY)
    assert candidate.deadline_status == "not_open" and candidate.application_opens is None
    assert candidate.application_link == raw.url


def test_course_table_targets_active_calls_and_retains_high_price():
    listing = page(CSHL + "courseshome.aspx", """
        <table><tr><td><a href="courses.aspx?course=c-old">Past</a></td>
        <td>Mar 9 - Mar 24, 2026</td><td>Jan 8, 2026</td></tr>
        <tr><td><a href="courses.aspx?course=c-mcn">Methods in Cancer Neuroscience</a></td>
        <td>Mar 9 - Mar 24, 2027</td><td>Jan 8, 2027</td></tr></table>
    """)
    url = CSHL + "courses.aspx?course=c-mcn"
    assert candidate_links(listing, limit=1) == [url]
    detail = page(url, """
        <div class="ctitle16">Methods in Cancer Neuroscience</div>
        <div class="cdate16">March 9 - 24, 2027</div>
        <div class="cdate16">March 9 - 24, 2027</div>
        <div class="cdate16">Application Deadline : January 8, 2027</div>
        <p>CSHL Courses are intensive. Students reside on campus for the duration of the course.</p>
        <p>Cost (includes food and housing): $5,225 USD</p>
        <p>No fees are due until accepted. Financial aid request (optional).</p>
        <a href="/coursesapplication.aspx?course=C-MCN&amp;year=27">Apply to the Course</a>
    """)
    assert looks_like_opportunity_page(detail)
    candidate = extract_candidate(detail, {"financial_access": {"approximate_currency_to_eur": {"USD": 0.9}}}, as_of=TODAY)
    assert candidate.title == "Methods in Cancer Neuroscience"
    assert candidate.deadline == date(2027, 1, 8) and candidate.duration_days == 16
    assert candidate.fee_eur == pytest.approx(4702.5)
    assert "housing" in candidate.fee_evidence and candidate.funding_available is not True
    assert not looks_like_opportunity_page(page(url, detail.html.replace("year=27", "year=26")))
    for cost in ["Cost (including board and lodging): $ 5,225 USD", "Tuition, Room & Board : $5,225 USD"]:
        alt = detail.html.replace("Cost (includes food and housing): $5,225 USD", cost)
        alt = alt.replace("Application Deadline", "Application &amp; Materials Deadline")
        assert looks_like_opportunity_page(page(url, alt))


def test_subscription_and_same_document_anchors_do_not_consume_budget():
    root = page("https://www.ans.org.au/acan-applications/", """
        <a href="#process">Application deadline</a>
        <a href="https://ans.us12.list-manage.com/subscribe?id=abc">Summer school application updates</a>
        <a href="https://www.ans.org.au/acan-applications/">Applications</a>
        <a href="/acan2027/ ">Summer School</a>
        <a href="/acan2027/#deadline">Application deadline</a>
    """)
    assert candidate_links(root, limit=1) == ["https://www.ans.org.au/acan2027/"]
    assert candidate_links(root) == ["https://www.ans.org.au/acan2027/"]


def test_codatas_announced_school_outweighs_an_older_edition():
    root = page("https://www.datascienceschools.org/schools/", """
        <div class="timeline-item"><p class="year">2025</p><p class="meta">Summer School</p>
          <p><a href="https://indico.ictp.it/event/10000/">Programme on Indico</a></p></div>
        <div class="timeline-item"><p class="year">2027 · announced</p>
          <p class="meta">Summer School &amp; Advanced Workshops · 26 Jul–13 Aug</p>
          <p><a href="https://indico.ictp.it/event/11450/">Programme on Indico</a></p></div>
    """)
    assert candidate_links(root, limit=1) == ["https://indico.ictp.it/event/11450/"]
