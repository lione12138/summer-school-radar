"""A school can guarantee specific nights while other expenses remain uncertain."""
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_brief import application_brief
from research_school_radar.discovery_content import discovery_overrides, prepare_discovery_page
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, deterministic_record_issues
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 30)
CALL = """
<main><h1>Summer School 2027</h1>
<p class="event-subtitle">Mapping our changing coasts</p>
<p>June 20 - June 25, 2027 – Nantes (France)</p>
<p>This Summer school is organized by the Coastal Research Group ( CRG ) network,
an association of universities. The CRG Summer School 2027 offers lectures for doctoral students.</p>
<h2>Venue</h2><p>University of Nantes, Nantes France</p>
<p>There is no registration fee for this Summer School.</p>
<p>For successful applicants: &gt; The Summer School WILL cover the following costs:
- The scientific program - Housing from Sunday June 20 to Friday June 25 (5 nights) at the Hotel Example
- Lunches and coffee breaks - Dinners on Thursday July 1.</p>
<p>The Summer School WILL NOT cover the following costs: - Transport - Lunch on Sunday June 20.</p>
<p>Application deadline: March 10, 2027. Apply using the form on this page.</p></main>"""


def page(html=CALL):
    source = Source("Search result", "https://example.edu/coasts", "discovery", "global", "search_result")
    return prepare_discovery_page(Page(source.url, "Misleading title", "funded flights", html, source, DAY))


def test_scoped_overnight_support_has_literal_evidence_and_requires_discovery_audit():
    with evaluation_date(DAY):
        doc = page()
        item = apply_hard_filters(extract_candidate(doc, {}, as_of=DAY), {})
        assert item.title == "Summer School 2027 Mapping our changing coasts"
        assert item.organizer == "Coastal Research Group" and item.mode == "in-person"
        assert item.mode_evidence == "June 20 - June 25, 2027 – Nantes (France)"
        assert item.fee_eur == 0 and item.funding_type == ["accommodation support"]
        terms = financial_terms(item)
        assert terms.accommodation == "covered" and terms.meals == terms.travel_support == "unknown"
        assert "5 nights" in item.funding_scope and "Dinners" not in item.funding_evidence
        assert not deterministic_record_issues(item, today=DAY) and not public_tier(item)
        packet = build_evidence_packet(item, [doc], None, RecordAuditConfig())
        for claim in (item.organizer, item.title, item.fee_evidence, item.funding_evidence, item.deadline_evidence):
            assert claim in doc.text and any(claim in s["text"] for s in packet if s["kind"] == "official_page")
        audited = replace(item, discovery_verified=True)
        assert public_tier(audited) == "funded"
        notes = {r["key"]: r["zh"] for r in application_brief(audited)}
        assert notes["fee"] == "免注册费" and "accommodation" in notes
        assert "meals" not in notes and "travel" not in notes


@pytest.mark.parametrize("change", [
    ("5 nights", "6 nights"), ("Friday June 25", "Thursday June 25"),
    ("Sunday June 20", "Sunday July 20"), ("- Transport", "- Housing"),
    ("- Transport", "- Additional tuition €900"),
])
def test_ambiguous_accommodation_is_not_published_even_if_registration_is_free(change):
    with evaluation_date(DAY):
        item = apply_hard_filters(extract_candidate(page(CALL.replace(*change)), {}, as_of=DAY), {})
        assert item.source_conflicts and not public_tier(replace(item, discovery_verified=True))


def test_article_tools_between_subtitle_and_dates_do_not_hide_the_subject():
    body = CALL.replace("<p>June", "<div><button>Print</button> <a>Share</a></div><p>June")
    doc = page(body)
    assert doc.title == "Summer School 2027 Mapping our changing coasts"
    assert doc.title in doc.text and "Print Share" in doc.text
    assert page(body.replace("Share", "Other programmes")).title == "Summer School 2027"


def test_search_text_cannot_supply_a_missing_network_or_title():
    doc = page(CALL.replace("CRG", "XYZ").replace("event-subtitle", "nav"))
    assert not doc.source.name and doc.title == "Summer School 2027"
    assert not discovery_overrides(doc).get("funding_available")
    assert not discovery_overrides(page(CALL.replace("WILL cover", "may cover"))).get("funding_available")
