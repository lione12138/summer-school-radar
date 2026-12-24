"""Dated calls on registered training catalogues must reach the normal gates."""
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.cli import _load_sources, collect_linked_opportunity_pages
from research_school_radar.extract import extract_candidate
from research_school_radar.fee_extraction import _extract_fee, _fee_to_eur
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.parse import candidate_links, looks_like_opportunity_page
from research_school_radar.publication import is_display_candidate, public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import load_yaml


TODAY = date(2026, 12, 23)
PROFILE = load_yaml(Path("config/profile.yaml"))
PROVIDER = "research_training_provider"
CARD = """<a href="/on-site/imaging/">
    <h3>Advanced Imaging in Neuroscience</h3>
    <span>March 30 – April 16, 2027</span><span>Apply by January 3</span>
    <span>Bordeaux, France</span></a>"""
DETAIL = """<h1>Advanced Imaging in Neuroscience</h1>
    <p>March 30 – April 16, 2027. Apply by January 3.</p>
    <h2>Course overview</h2><p>Hands-on training in person at the research centre.</p>
    <p>Venue: Bordeaux, France.</p>
    <h2>Registration</h2><p>Fee : 4.500 € (includes tuition fee, accommodation and meals).</p>
    <p>A limited number of travel grants are available for this course.</p>"""


def _page(html, title="Upcoming courses", kind=PROVIDER, url="https://provider.example/"):
    source = Source("Research institute", url, "2", "continental Europe", kind)
    return Page(url, title, BeautifulSoup(html, "html.parser").get_text(" ", strip=True), html, source, TODAY)


def test_registered_catalogue_opens_course_intake_without_changing_trust():
    cajal = next(s for s in _load_sources(Path("config/sources.yaml")) if s.name == "CAJAL Training")
    assert cajal.source_type == PROVIDER and str(cajal.layer) == "2"


@pytest.mark.parametrize("workers", [1, 2])
def test_provider_calls_survive_link_and_detail_gates_but_not_the_fee_ceiling(monkeypatch, workers):
    root = _page('<a href="/rules/">Application rules</a>' + CARD)
    assert candidate_links(root, limit=1) == ["https://provider.example/on-site/imaging/"]

    def fetch(source):
        if source.url.endswith("/rules/"):
            return _page("<p>Registration rules</p>", "Policies", url=source.url)
        return _page(DETAIL, "Advanced Imaging in Neuroscience", url=source.url)

    monkeypatch.setattr("research_school_radar.cli.fetch_source", fetch)
    pages, errors = collect_linked_opportunity_pages([root], 2, max_workers=workers)
    assert len(pages) == 1 and not errors
    with evaluation_date(TODAY):
        row = extract_candidate(pages[0], PROFILE)
        apply_hard_filters(row, PROFILE)
        assert row.start_date == date(2027, 3, 30) and row.deadline == date(2027, 1, 3)
        assert row.fee_eur == 4500 and "4.500 €" in row.fee_evidence
        assert not is_display_candidate(row)


def test_other_provider_course_call_can_be_announced_before_applications_open():
    text = """<h1>Methods in Climate Modelling</h1><p>Course overview. June 14 – July 2, 2027.
              Applications will open on January 4 2027. In person at the research centre.</p>"""
    detail = _page(text, "Methods in Climate Modelling", url="https://other.example/course/1")
    assert looks_like_opportunity_page(detail)
    with evaluation_date(TODAY):
        row = extract_candidate(detail, PROFILE)
        assert row.start_date == date(2027, 6, 14)
        assert row.deadline is None and row.deadline_status == "not_open"
        assert not is_display_candidate(row)


def test_single_link_article_can_supply_its_own_schedule_without_bleeding_into_siblings():
    root = _page("""
        <article><h3>Other research methods</h3><a href="/other">Details</a></article>
        <article><h3>Survey methodology</h3><p>14–18 June 2027</p>
            <p>Apply by 25 March 2027</p><a href="/survey">Details</a></article>
        <article><h3>Virtual course</h3><p>14–18 July 2027</p>
            <p>Apply by 25 March 2027</p><a href="/remote">Details</a></article>""")
    assert candidate_links(root) == ["https://provider.example/survey"]


@pytest.mark.parametrize("html", [
    CARD.replace("2027", "2026"),
    CARD.replace("January 3", "October 3, 2026"),
    CARD.replace("March 30 – April 16, 2027", "2027"),
    CARD.replace("March 30 – April 16, 2027", "March 30 – April 16, 2027. May 1-5, 2027"),
    CARD.replace("Advanced Imaging in Neuroscience", "Imaging Conference"),
    CARD.replace("Advanced Imaging in Neuroscience", "PhD Positions in Neuroscience"),
    CARD.replace("Advanced Imaging in Neuroscience", "English language course"),
    CARD.replace("Apply by January 3", "Research group"),
    '<li><a href="/policies/">Our policies</a>' + CARD + '</li>',
])
def test_new_dated_call_signal_stays_local_and_specific(html):
    links = candidate_links(_page(html))
    if "Our policies" in html:
        assert links == ["https://provider.example/on-site/imaging/"]
    else:
        assert not links


def test_dated_course_signal_is_not_global_and_respects_blocked_domains():
    assert not candidate_links(_page(CARD, kind="university"))
    assert not looks_like_opportunity_page(_page(DETAIL, kind="research_network"))
    assert not candidate_links(_page(CARD), blocked_domains=["provider.example"])


def test_provider_navigation_does_not_displace_a_dated_course():
    html = """<article><h2>Check out the on-site course programme</h2>
              <a href="/courses">More</a></article>""" + CARD
    assert candidate_links(_page(html)) == ["https://provider.example/on-site/imaging/"]


@pytest.mark.parametrize("label", ["Virtual course", "Online course"])
@pytest.mark.parametrize("title", ["Research methods", "Advanced Course in Genomics", "Climate Summer School"])
def test_virtual_provider_header_beats_generic_onsite_footer(label, title):
    text = (f"{label}. {title}. Course overview. How to apply. 22-26 February 2027. "
            "Application deadline: 5 January 2027. Fee: EUR 50. Support is available to all participants, "
            "whether attending onsite or virtually.")
    page = _page(text, title)
    assert not looks_like_opportunity_page(page)
    assert extract_candidate(page, PROFILE, as_of=TODAY) is None


@pytest.mark.parametrize("title,text", [
    ("Admission", DETAIL + " PhD admissions"),
    ("Imaging conference", DETAIL),
    ("Imaging symposium", DETAIL),
    ("Imaging webinar", DETAIL),
    ("Dated catalogue", DETAIL + " April 18-26, 2027."),
    ("Generic contact", "Course overview. How to apply."),
])
def test_no_generic_course_detail_admission(title, text):
    assert not looks_like_opportunity_page(_page(text, title))


@pytest.mark.parametrize("amount,expected", [("4.500 €", 4500), ("€3.200", 3200), ("85.50 EUR", 85.5)])
def test_fee_label_does_not_end_inside_an_amount(amount, expected):
    fee = _extract_fee(f"Registration Fee : {amount} (includes meals). Contact us for details.")
    assert amount in fee
    assert _fee_to_eur(fee, PROFILE) == expected


def test_included_costs_do_not_absorb_the_next_application_year():
    fee = _extract_fee("Fee: 120.00 € (includes tuition and meals) Applications will open in January 2027")
    assert fee == "120.00 € (includes tuition and meals)"
    assert _fee_to_eur(fee, PROFILE) == 120


@pytest.mark.parametrize("cost,tier", [("4.500 €", ""), ("180 €", "competitive")])
def test_partial_award_details_cannot_erase_a_separate_grant_limit(cost, tier):
    html = DETAIL.replace("4.500 €", cost) + """
        <p>Apply for support with a separate form. Travel grants</p>
        <p>What it covers: part of the registration fees and travel costs.
        The amount is decided individually.</p>"""
    with evaluation_date(TODAY):
        row = apply_hard_filters(extract_candidate(_page(html), PROFILE), PROFILE)
        assert "limited number" in row.funding_evidence
        assert row.funding_scope != "registration fee covered"
        assert financial_terms(row).support_status == "conditional"
        assert financial_terms(row).travel_support == "conditional"
        assert public_tier(row) == tier
        assert not row.fully_qualified or row.fee_eur <= 400


@pytest.mark.parametrize("terms", [
    "The registration fee covers meals and the course materials.",
    "A grant covers part of the registration fee.",
    "The registration fee is partially covered.",
    "Scholarships cover up to 30% of the registration fee.",
    "The registration fee will not be covered.",
])
def test_fee_inclusions_and_partial_support_do_not_promise_a_waiver(terms):
    row = extract_candidate(_page(DETAIL + "<p>" + terms + "</p>"), PROFILE, as_of=TODAY)
    assert row.funding_scope != "registration fee covered"
