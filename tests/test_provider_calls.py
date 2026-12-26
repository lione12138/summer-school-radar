"""Unambiguous labelled school calls on official training portals."""
from dataclasses import replace
from datetime import date

import pytest
from bs4 import BeautifulSoup

from research_school_radar.date_extraction import _date_ranges
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.parse import candidate_links, looks_like_opportunity_page
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 25)
NAME = "Regional School on Statistical Inference"
BASE = "https://example.edu/events/regional-2027/"
TEMPLATE = f"""
<h1>{NAME}</h1>
<div><span>Overview:</span><span>A five-day school for early-career researchers and PhD students, including lectures and practical sessions.</span></div>
<div><span>Status:</span><span>Open</span></div>
<div><span>Applications:</span><span>15 Dec 2026 - 15 Jan 2027</span></div>
<div><span>Apply</span><span><a href="https://example.edu/forms/regional">HERE</a></span></div>
<div><span>Location (Format):</span><span>River City, France (Hybrid)</span></div>
<div><span>Event dates:</span><span>26 Apr 2027 - 30 Apr 2027</span></div>
<div><span>Open to:</span><span>Asia-Pacific, Europe</span></div>
<h2>About the school</h2><p>Selected participants receive support for travel and accommodation within set limits.</p>
<h2>Who can apply?</h2><ul><li>Master Students</li><li>PhD Students</li></ul>
<p>Applicants must reside in France, Germany or Japan. Undergraduate students are not eligible.</p>
<h2>What costs are covered for participants?</h2><ul><li>Travel</li><li>Accommodation</li><li>School fees</li></ul>
<h2>How to apply?</h2><p>Please submit your application using the link above.</p>"""


def provider(body):
    source = Source("Regional society", BASE, "1", "global", "research_training_provider")
    text = clean_space(BeautifulSoup(body, "html.parser").get_text(" "))
    return Page(BASE, NAME + " School", text, body, source, DAY)


def test_labelled_provider_call_keeps_the_application_period_and_teaching_dates_separate():
    page = provider(TEMPLATE)
    assert looks_like_opportunity_page(page)
    with evaluation_date(DAY):
        row = extract_candidate(page, {})
        assert row.title == NAME and row.application_link == BASE
        assert row.start_date == date(2027, 4, 26) and row.end_date == date(2027, 4, 30)
        assert row.duration_days == 5 and row.duration_evidence in page.text
        assert row.application_opens == date(2026, 12, 15) and row.deadline == date(2027, 1, 15)
        assert row.deadline_evidence == "Applications: 15 Dec 2026 - 15 Jan 2027"
        assert row.mode == "hybrid" and row.location == "River City, France" and row.mode_evidence in page.text
        assert "Asia-Pacific" in row.eligibility and "reside in France" in row.eligibility
        assert "Undergraduate students are not eligible" in row.eligibility
        assert row.funding_evidence in page.text and "Selected participants" in row.funding_scope
        assert financial_terms(row).support_status == "conditional"
        assert not apply_hard_filters(row, {}).failed_hard_conditions
    assert extract_candidate(page, {}, as_of=date(2026, 12, 12)).deadline_status == "not_open"
    assert extract_candidate(page, {}, as_of=date(2027, 1, 16)).deadline_status == "closed"


def test_year_tail_cannot_become_a_second_course_or_application_period():
    assert len(_date_ranges("26 Apr 2027 - 30 Apr 2027")) == 1
    assert len(_date_ranges("Applications: 15 Dec 2026 - 31 Dec 2026", application_window=True)) == 1


def test_restricted_costs_keep_the_original_condition():
    page = provider(TEMPLATE.replace("Selected participants receive support for travel and accommodation within set limits.", "")
                    .replace("Accommodation</li>", "Accommodation (for international students)</li>"))
    row = extract_candidate(page, {}, as_of=DAY)
    assert "for international students" in row.funding_evidence
    assert financial_terms(row).support_status == "conditional"


def test_no_new_signal_for_an_ordinary_listing_or_out_of_scope_host():
    card = "<p>Training School Start date: 26 April 2027 End date: 30 April 2027 Application deadline: 15 January 2027</p>"
    listing = provider(f"<h1>{NAME}</h1>" + card * 2)
    assert extract_candidate(listing, {}, as_of=DAY) is None
    item = provider(TEMPLATE)
    wrong = replace(item, source=replace(item.source, source_type="news"))
    assert not looks_like_opportunity_page(wrong)


@pytest.mark.parametrize("change", [
    ("(Hybrid)", "(Online)"), ("Status:", "Later:"), ("Open</span>", "Closed</span>"),
    ("Applications:", "Grant applications:"), ("15 Jan 2027", "28 Apr 2027"),
    ("15 Jan 2027", "15 Jan 2026"), ("Event dates:", "Arrival dates:"),
    ("A five-day school", "Applicants may choose either or both of the following options. A five-day school"),
    ("<h2>About the school</h2>", "<p>Application deadline: 20 January 2027.</p>"),
    ("<span>Apply</span>", "<span>Not available</span>"), ("https://example.edu/forms/regional", "javascript:void(0)"),
    ("https://example.edu/forms/regional", "https://[malformed"), ("https://example.edu/forms/regional", "#"),
    ("<span>Status:", "<span hidden>Status:"),
    ("<h2>Who can apply?", "<h2 hidden>Who can apply?"),
    ("<h2>About the school</h2>", '<script type="application/ld+json">'
                                  '{"@type":"Event","startDate":"2027-05-01"}</script>'),
])
def test_contradictory_incomplete_or_unsafe_detail_pages_provide_no_extra_records(change):
    page = provider(TEMPLATE.replace(*change))
    assert not looks_like_opportunity_page(page)
    assert extract_candidate(page, {}, as_of=DAY) is None


def test_one_dated_div_teaser_supports_a_bare_link_and_scoped_invitation():
    teaser = """<div><div><h3>Delta Winter School</h3><time datetime="2027-03-15">March</time></div>
                    <a href="/events/delta-winter-school">read more</a></div>"""
    listing = provider(f"<article><h2>Events</h2>{teaser}</article>")
    listing = replace(listing, source=replace(listing.source, source_type="research_network"))
    assert candidate_links(listing) == ["https://example.edu/events/delta-winter-school"]
    for changed in (teaser.replace("2027", "2025"), teaser.replace("Delta", "Other"),
                    teaser.replace("<div>", "<div><h2>Other programme</h2>", 1),
                    teaser.replace("read more", 'read more</a><a href="/other">another'),
                    teaser.replace('href="/events', 'href="https://other.example.org/events')):
        assert not candidate_links(replace(listing, html=changed))
    detail = provider("""<h1>Delta Winter School</h1>15 - 19 March 2027.
        River University invites PhD students and early-career researchers from the Delta region
        to participate in the Delta Winter School. Apply by 15 January 2027.""")
    row = extract_candidate(detail, {}, as_of=DAY)
    assert "from the Delta region" in row.eligibility


def test_new_teaser_does_not_promote_a_one_day_structured_event_via_a_wider_page_range():
    from research_school_radar.publication import is_display_candidate

    page = provider("""
      <h1>Delta Winter School</h1>
      <p>Date 15 - 19 March 2027 Location Stockholm, Sweden. Apply by 15 January 2027. In-person.</p>
      <script type="application/ld+json">
      {"@type":"Event","name":"Delta Winter School","startDate":"2027-03-15","endDate":"2027-03-15"}
      </script>""")
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(page, {}), {})
        assert row.duration_days == 1 and not is_display_candidate(row)
