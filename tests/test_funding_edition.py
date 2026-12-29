from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.cli import _refresh_generated_candidates
from research_school_radar.extract import extract_candidate, sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.funding_edition import funding_edition_conflict
from research_school_radar.models import Page, Source
from research_school_radar.publication import approved_scanner_records, is_archive_candidate, public_tier
from research_school_radar.publication_batch import finalize_publication
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


TODAY = date(2026, 12, 30)
OLD = "Participants receive a stipend of $650 per week for the 2026 summer research program."
CALL = f"""
<main><h1>Applied Physics Summer School 2027</h1>
<p>This in-person summer school offers research training in physics.</p>
<h3>Program Dates</h3><p>Application deadline: February 18, 2027.</p>
<p>The 20267 program period is May 24 through July 30, 2027.</p>
<h3>Financial Support</h3>
<p>Students accepted to the REU program will receive the following financial support:</p>
<ol><li>Travel cost support (upto $930).</li>
<li>Stipend of $680/wk (with the final paycheck dispersed upon receipt of the final research paper).</li>
<li>University of Lakes dormitory housing.</li><li>Food allowance $175/wk</li>
<li>$350 is provided to support each student’s research project and is paid to vendors on requests from mentors.</li></ol>
<h3>FAQ</h3><p>Will I be paid? {OLD}</p></main>
"""


def page(html=CALL):
    source = Source("Applied Physics", "https://example.edu/physics", "1", "Europe", "research_training_provider",
                    health_id="physics", programme_key="physics", follow_links=False)
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(source.url, "Applied Physics Summer School 2027", text, html, source, TODAY)


def test_current_award_is_bound_to_the_visible_schedule_and_omits_vendor_payments():
    root = page()
    with evaluation_date(TODAY):
        item = extract_candidate(root, {})
        assert item.funding_evidence in root.text
        assert "$680/wk" in item.funding_evidence and "$175/wk" in item.funding_evidence
        assert "$930" in item.funding_evidence and "final paycheck" in item.funding_evidence
        assert "$650" not in item.funding_evidence and "$350" not in item.funding_evidence
        assert item.funding_scope == item.funding_evidence
        assert set(item.funding_type) == {"stipend", "travel grant", "accommodation support", "meal support"}
        assert public_tier(apply_hard_filters(item, {})) == "funded"


@pytest.mark.parametrize("html", [
    CALL.replace("<h3>Financial", "<h3 hidden>Financial"),
    CALL.replace("<h3>Financial", "<h3>Previous programme</h3><h3>Financial"),
    CALL.replace("<h3>Financial", "<h3>Financial Support</h3><h3>Financial"),
    CALL.replace("The 20267", "The 2026"),
    CALL.replace("</ol>", "</ol><p>Only available for some students.</p>"),
    CALL.replace("</ol>", "</ol>Only available for some students."),
    CALL.replace("the REU program", "the 2026 program"),
    CALL.replace("will receive", "may receive"),
    CALL.replace("Food allowance", "Stipend of"),
], ids=["hidden", "unrelated", "duplicate", "wrong-calendar", "limitation", "plain-text", "old-support",
        "uncertain", "duplicate-award"])
def test_ambiguous_support_never_repairs_last_years_faq(html):
    with evaluation_date(TODAY):
        item = extract_candidate(page(html), {})
        assert "2026 summer research program" in item.funding_evidence
        assert not public_tier(apply_hard_filters(item, {}))


def test_a_window_mixing_an_allowance_with_a_vendor_payment_cannot_be_promoted():
    with evaluation_date(TODAY):
        root = page(CALL.replace("Food allowance", "Some students receive a food allowance"))
        item = apply_hard_filters(extract_candidate(root, {}), {})
        assert not public_tier(item)
        assert "funding evidence includes project costs paid to vendors" in item.failed_hard_conditions


@pytest.mark.parametrize("source_change", [{"layer": "2"}, {"programme_key": ""}, {"follow_links": True}])
def test_cannot_replace_evidence_from_an_unregistered_or_multiple_programme_page(source_change):
    root = page()
    root.source = replace(root.source, **source_change)
    with evaluation_date(TODAY):
        assert not public_tier(apply_hard_filters(extract_candidate(root, {}), {}))


def test_refresh_quarantines_the_stale_award_even_if_registration_is_free():
    with evaluation_date(TODAY):
        original = replace(sample_candidate({}), funding_evidence=OLD, funding_available=True,
                           fee="Free registration", fee_eur=0)
        row, = _refresh_generated_candidates([original], {})
        assert "funding evidence refers to another edition" in row.failed_hard_conditions
        assert row.financial_access_status != "funded"
        assert row.funding_evidence == OLD and not public_tier(row)
        batch = finalize_publication([row], {})
        assert not batch.visible and batch.snapshot == [row]
        assert not approved_scanner_records([row], batch.visible)
    with evaluation_date(date(2028, 1, 1)):
        assert not is_archive_candidate(apply_hard_filters(row, {}))


def test_do_not_use_deadlines_amounts_or_multiple_years_as_an_edition_conflict():
    start, end = date(2027, 5, 24), date(2027, 7, 30)
    assert funding_edition_conflict(OLD, start, end)
    assert funding_edition_conflict("The stipend for 2026 is £4,500.", start, end)
    assert not funding_edition_conflict(OLD, date(2026, 12, 28), date(2027, 1, 8))
    for quote in (
        OLD.replace("2026", "2027"), OLD + " The stipend for 2027 is $680.",
        "Travel grants of $2026 are available.", "Grants for the 2026/27 programme.",
        "Stipends require an application by December 2026.",
    ):
        assert not funding_edition_conflict(quote, start, end)
