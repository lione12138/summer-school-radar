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
from research_school_radar.stipend_terms import stipend_terms
from research_school_radar.utils import clean_space, load_yaml


DAY = date(2026, 12, 28)
PROFILE = load_yaml(Path("config/profile.yaml"))
BASE = "https://science.example.edu/"


def _pages(name, titles, heading, bodies):
    roles = ("programme",) if len(bodies) == 2 else ("application", "support")
    source = Source(name, BASE, "1", "North America", "research_training_provider", health_id="sample-reu",
                    programme_key="sample-reu", follow_links=False, evidence_urls={r: BASE + r for r in roles})
    urls = [BASE, *source.evidence_urls.values()]
    nav = "".join(f'<a href="{url}">Page {i}</a>' for i, url in enumerate(urls))
    pages = []
    for i, (url, title, body) in enumerate(zip(urls, titles, bodies)):
        html = f"<title>{title}</title><header><h1>{heading}</h1><nav>{nav}</nav></header><main>{body}</main>"
        owner = source if not i else replace(source, url=url, registry_id=BASE, health_id="", follow_links=True,
                                             notes="Linked from " + BASE)
        text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
        pages.append(Page(url, title, text, html, owner, DAY))
    return pages


def _calendar():
    title = "Materials and Mechanics REU"
    shared = """<a href="https://docs.google.com/forms/d/e/SAMPLE/viewform">Apply Now</a>
    December 1, 2026 Application open now February 5, 2027 Student application deadline
    February 12, 2027 Recommendation deadline"""
    home = """Summer Research in Materials and Mechanics at the University of Lakes (MM@UL)
    A paid 10-week summer research experience at the University of Lakes for undergraduates interested in physics.
    Now accepting applications through February 5, 2027.
    10 weeks of mentored lab research Paid stipend, housing, and travel"""
    dates = """MM@UL is open to undergraduate students who are U.S. citizens or permanent residents,
    who will still be enrolled as undergraduates after summer 2027, and who can take part in person for the full program,
    May 24 to July 30, 2027. A $7,000 stipend for the 10 weeks On-campus housing at UL Travel support of up to
    $500 to and from the program The program runs May 24 to July 30, 2027. Move-in is Sunday, May 23."""
    return _pages("University of Lakes " + title, [title, "Eligibility & Dates – " + title], title,
                  [home + shared, dates + shared])


def _lab():
    suffix = " – Department of Physics | LSU"
    home = """Summer Research Experience for Undergraduates (REU) in Quantum Science May 24,2027 – July 29,2027
    The Department of Physics at Lakes State University, offers research projects for ten weeks each summer.
    Each student is assigned to a specific faculty member’s research laboratory, where the student works closely
    with the faculty mentor and other students."""
    call = """Students who will graduate at the end of the Spring 2027 term are not eligible for this program.
    Participants must be either U.S. citizens or permanent residents of the U.S. or its possessions (NSF requirement).
    To apply, please click the link and submit the online application form
    <a href="https://apply.example.edu/reu-physics">https://science.example.edu/reu/</a>
    ALL MATERIALS SHOULD BE RECEIVED IN OUR OFFICE BY FEB 1, 2027"""
    support = """Participants in the 10-week program are provided $7000 stipends, housing in nearby apartments,
    and $2,000 for food. In addition, they receive up to $1000 for documented travel expenses (direct travel only).
    The costs of some optional planned recreational activities (e.g., rafting) are borne by the student."""
    titles = [s + suffix for s in ["Program Description", "How to Apply", "What Participants Receive"]]
    return _pages("Lakes State University Quantum Science REU", titles, "Lakes State University", [home, call, support])


def _stations():
    rows = ["Dates Activity", "January 25, 2027 Application opens", "February 22, 2027 Application deadline",
            "March 2027 Selection", "April-May 2027 Onboarding", "June 16-18, 2027 Program orientation in Lakes",
            "June 21-August 27, 2027 Research and Extension experience at stations",
            "August 30-September 1, 2027 Final capstone & symposium in Lakes"]
    shared = """Applicants must be: currently enrolled as an undergraduate student at Lakes State University
    or a local college; and available for the full 11-week summer program."""
    shared += "<table>" + "".join(f"<tr><td>{r}</td></tr>" for r in rows) + "</table>"
    home = """Paid Summer Research Experience | Summer 2027
    GROW Here (Growth and Research) is a paid summer undergraduate research and Extension program at Lakes State
    University (LSU) focused on wetland ecology. Students have an immersive 11-week experience at LSU Branch
    Experiment Stations located across Oregon. The program begins in Lakes before students travel to their
    host stations for fieldwork. Conduct faculty-mentored research."""
    form = "https://example.qualtrics.com/jfe/form/SV_TEST"
    call = f'GROW Here <a href="{form}">Apply Now</a> <a href="{form}">Submit Your Application</a>'
    support = """All GROW Here participants receive a paid summer appointment for the full 11-week program.
    The $6,000 stipend is designed to cover costs. To help with lodging, each student receives housing support
    for both the Lakes-based program activities and their summer station placement."""
    titles = ['"GROW Here" Research and Extension Experiences for Undergraduates (REEU)',
              "REEU How to Apply", "REEU Student Support"]
    return _pages("Lakes State University GROW Here REEU", [s + " | College of Agriculture" for s in titles],
                  "GROW Here", [home + shared, call + shared, support])


def _read(pages, day=DAY):
    with evaluation_date(day):
        skips = {}
        rows = extract_with_programme_evidence(pages, PROFILE, skips)
        assert len(rows) == 1, skips
        row = apply_hard_filters(rows[0], PROFILE)
        assert row.identity_key == "sample-reu:2027" and not deterministic_record_issues(row)
        packet = build_evidence_packet(row, pages, [], RecordAuditConfig())
        for field in ("duration_evidence", "mode_evidence", "funding_evidence", "funding_scope",
                      "eligibility", "deadline_evidence", "opening_evidence"):
            quote = getattr(row, field)
            if quote:
                assert any(quote in x["text"] and x["source_url"] == row.evidence_sources[field] for x in packet)
        return row, public_tier(row)


def test_student_deadline_is_not_the_later_reference_deadline_or_move_in_day():
    pages = _calendar()
    row, tier = _read(pages)
    assert row.deadline == date(2027, 2, 5) and "February 12" not in row.deadline_evidence
    assert row.start_date == date(2027, 5, 24) and row.duration_days == 68
    assert row.application_link == BASE and row.evidence_sources["mode"] == pages[1].url
    assert "up to $500" in row.funding_evidence and tier == "funded"
    terms = financial_terms(row)
    assert (terms.accommodation, terms.meals, terms.travel_support) == ("covered", "unknown", "offered")
    assert "$7,000 stipend" in row.financial_summary and "up to $500" in row.financial_summary
    assert "校内住宿" in financial_summary_zh(row) and "往返差旅补助上限 $500" in financial_summary_zh(row)
    closed, tier = _read(pages, date(2027, 2, 6))
    assert closed.deadline_status == "closed" and not tier


def test_lab_dates_with_no_space_after_comma_retain_the_year_and_optional_cost():
    pages = _lab()
    row, tier = _read(pages)
    assert row.start_date == date(2027, 5, 24) and row.duration_days == 67
    assert row.deadline == date(2027, 2, 1) and row.application_link == pages[1].url
    assert row.evidence_sources["eligibility"] == pages[1].url and "not eligible" in row.eligibility
    assert row.evidence_sources["funding"] == pages[2].url and "up to $1000" in row.funding_evidence
    assert "borne by the student" in row.funding_scope and row.fee_eur is None and tier == "funded"
    terms = financial_terms(row)
    assert (terms.accommodation, terms.meals, terms.travel_support) == ("covered", "unknown", "conditional")
    assert "$2,000 food allowance" in row.financial_summary and "Campus housing" not in row.financial_summary
    assert "Documented direct travel up to $1000" in row.financial_summary
    zh = financial_summary_zh(row)
    assert "餐补 $2,000" in zh and "凭票报销，最高 $1000" in zh and "自选活动自费" in zh


def test_station_placement_requires_open_window_and_one_compulsory_itinerary():
    pages = _stations()
    row, tier = _read(pages)
    assert row.deadline_status == "not_open" and not tier
    assert row.application_opens == date(2027, 1, 25) and row.deadline == date(2027, 2, 22)
    assert row.start_date == date(2027, 6, 16) and row.end_date == date(2027, 9, 1)
    assert row.duration_days == 78 and not row.sessions
    terms = financial_terms(row)
    assert (terms.accommodation, terms.meals, terms.travel_support) == ("conditional", "unknown", "unknown")
    assert "Housing assistance" in row.financial_summary and "住房补助" in financial_summary_zh(row)
    assert _read(pages, row.application_opens)[1] == "funded"


def test_station_travel_allowance_requires_a_matching_activity_base_and_an_explicit_offer():
    pages = _stations()
    terms = """Housing may include university residence halls, Branch Experiment Station housing, apartments,
    shared rentals, or other approved accommodations. Program staff work closely with students and station
    personnel to identify housing options that are safe, affordable, and convenient.
    Transportation Support Getting Where You Need to Go Participants receive a travel allowance to help offset
    transportation costs associated with the program. Support is intended to assist with travel to and from Lakes,
    transportation to assigned Branch Experiment Stations, and local travel related to research and program activities."""
    support = pages[-1]
    for city in ("Lakes", "Elsewhere"):
        html = support.html.replace("</main>", " " + terms.replace("Lakes", city) + "</main>")
        pages[-1] = replace(support, html=html, text=clean_space(BeautifulSoup(html, "html.parser").get_text(" ")))
        row, tier = _read(pages, date(2027, 1, 25))
        assert tier == "funded"
        assert ("交通补助" in financial_summary_zh(row)) == (city == "Lakes")
        assert financial_terms(row).travel_support == ("offered" if city == "Lakes" else "unknown")


@pytest.mark.parametrize("factory", [_calendar, _lab, _stations])
def test_reu_summary_needs_matching_terms_cohort_and_support(factory):
    row, _ = _read(factory())
    for change in ({"funding_available": False}, {"funding_evidence": "No support."},
                   {"funding_scope": row.funding_scope + " Only for selected students."},
                   {"duration_days": 11}, {"fee_eur": 400.0}):
        changed = replace(row, **change)
        assert not stipend_terms(changed)
        assert financial_terms(changed).accommodation != "covered"


@pytest.mark.parametrize("factory,index,old,new", [
    (_calendar, 1, "February 5", "February 6"),
    (_calendar, 1, "in person", "online"),
    (_calendar, 1, "SAMPLE/viewform", "OTHER/viewform"),
    (_calendar, 1, "July 30", "July 17"),
    (_calendar, 1, "at UL", "at UL. Housing is not guaranteed"),
    (_lab, 1, "apply.example.edu", "apply.other.edu"),
    (_lab, 1, "FEB 1, 2027", "FEB 1, 2026"),
    (_lab, 2, "$7000", "$7000 or $500"),
    (_lab, 2, "direct travel only", "direct travel only, mandatory $100 charge"),
    (_lab, 2, "borne by", "borne by others. Applications closed. Paid by"),
    (_lab, 2, "</main>", "Registration fee $50</main>"),
    (_lab, 2, BASE + "application", BASE + "wrong"),
    (_stations, 1, "June 16-18", "June 15-18"),
    (_stations, 1, "January 25", "January 26"),
    (_stations, 1, "</main>", "Applications will open in March 2027</main>"),
    (_stations, 2, "All GROW Here", "Selected GROW Here"),
    (_stations, 2, "Lakes-based", "Other-based"),
    (_stations, 2, "</main>", " Additional deadline: March 1, 2027</main>"),
])
def test_reject_conflicts_on_the_linked_pages(factory, index, old, new):
    pages = factory()
    page = pages[index]
    assert old in page.html
    html = page.html.replace(old, new, 1)
    pages[index] = replace(page, html=html, text=clean_space(BeautifulSoup(html, "html.parser").get_text(" ")))
    with evaluation_date(DAY):
        assert not extract_with_programme_evidence(pages, PROFILE)


@pytest.mark.parametrize("factory", [_calendar, _lab, _stations])
def test_partial_or_stale_sets_do_not_supply_a_public_record(factory):
    pages = factory()
    with evaluation_date(DAY):
        assert not extract_with_programme_evidence(pages[:-1], PROFILE)
        assert not extract_with_programme_evidence(pages + [pages[-1]], PROFILE)
        pages[-1].stale_if_error = True
        assert not extract_with_programme_evidence(pages, PROFILE)
