from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.discovery_input import prepare_discovery_page, verified_discovery_claims
from research_school_radar.evidence import required_page_quotes
from research_school_radar.extract import extract_candidate
from research_school_radar.models import Page, Source
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.recovered_calls import connect_recovered_calls
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 28)
TITLE = "ABC Winter School 2027: Coastal Dynamics"
PARENT = "https://example.edu/abc-winter-school-2027-coastal-dynamics"
PORTAL = "https://apply.example.org/events/abc-winter-school-2027-coastal-dynamics"
NOTICE = f'<p>Registration details and application instructions are available on <a href="{PORTAL}">Campus</a>.</p>'
TERMS = """<p>Application deadline: 15 January 2027.</p>
<p>Registration Fees Master’s students: €50 All other participants: €80</p>
<p>The registration fee includes lunches. Contact school@example.edu for details.</p>"""
CALL = f"""<main><h1>{TITLE}</h1><p>Event Start date 15 Mar, 2027 09:00 CET Event End Date 19 Mar, 2027 17:00 CET</p>
<p>Winter School organised by ABC in collaboration with the Coastal Research Laboratory (CRL).</p>
<p>Graduate students will conduct field research in coastal dynamics.</p>{TERMS}{NOTICE}</main>"""
FORM = f"""<main><h1>{TITLE}</h1><p>Runs 15 Mar 2027 to 19 Mar 2027</p>
<p>Graduate students will conduct field research in coastal dynamics.</p>
{TERMS}<p>Format On site Applications open 14 Dec 2026</p><p>Log in to apply for the school.</p></main>"""


def parse(url, html, notes=""):
    src = Source("Search", url, "discovery", "global", "search_result", notes=notes)
    page = prepare_discovery_page(Page(url, "", "", html, src, DAY))
    row = extract_candidate(page, {"financial_access": {"approximate_currency_to_eur": {"EUR": 1}}})
    return row, page


@pytest.fixture
def pair():
    with evaluation_date(DAY):
        lead, parent = parse(PARENT, CALL)
        child, portal = parse(PORTAL, FORM, "Lead: " + PARENT)
        yield lead, parent, child, portal


def test_only_the_route_comes_from_the_recovered_page_and_requires_both_documents(pair):
    lead, parent, child, portal = pair
    [row] = connect_recovered_calls([lead], [child], [parent, portal])
    assert lead.application_link == PARENT and not lead.evidence_excerpts
    assert row.source_url == PARENT and row.application_link == PORTAL
    assert row.organizer == lead.organizer and row.mode == lead.mode
    assert row.fee_eur == 80 and not row.discovery_verified
    packet = build_evidence_packet(row, [parent, portal], [], RecordAuditConfig())
    docs = [e for e in packet if e["kind"] == "official_page"]
    for url, quote in required_page_quotes(row):
        assert any(e["source_url"] == url and quote in e["text"] for e in docs)

    def claim(url, quote):
        chunk = next(e for e in docs if e["source_url"] == url and quote in e["text"])
        return {"verified": True, "quote": quote, "evidence_ids": [chunk["id"]]}

    claims = {"official_source": claim(PARENT, lead.organizer),
              "research_training": claim(PARENT, "conduct field research in coastal dynamics."),
              "application_link": claim(PORTAL, "Log in to apply for the school.")}
    response = {"verdict": "pass", "discovery_verification": claims}
    assert verified_discovery_claims(response, packet, row)
    for url in (PARENT, PORTAL):
        assert not verified_discovery_claims(response, [e for e in packet if e["source_url"] != url], row)
    claims["application_link"] = claim(PARENT, row.evidence_excerpts["application_notice"])
    assert not verified_discovery_claims(response, packet, row)


@pytest.mark.parametrize("changed", [
    FORM.replace("€80", "€90"), FORM.replace("15 January", "18 January"), FORM.replace("19 Mar", "20 Mar"),
    FORM.replace("school@example.edu", "school@example.edu.invalid"), FORM.replace("Log in to apply", "Log in"),
    FORM.replace("Log in to apply", "Apply now or log in to apply"), FORM.replace("Coastal", "Marine"),
    FORM.replace("Log in to apply", '<span style="display:none">Log in to apply</span>'),
    FORM.replace("school@example.edu", '<span style="visibility:hidden">school@example.edu</span>'),
    FORM.replace("On site", "Online only"), FORM.replace("2027", "2028"),
])
def test_no_borrowing_across_inconsistent_or_ambiguous_portals(pair, changed):
    lead, parent, _, _ = pair
    child, portal = parse(PORTAL, changed, "Lead: " + PARENT)
    assert connect_recovered_calls([lead], [child], [parent, portal]) == [lead, child]


def test_hidden_duplicated_stale_and_independently_retrieved_links_do_not_join(pair):
    lead, parent, child, portal = pair
    for html in (CALL.replace("<p>Registration details", "<p hidden>Registration details"),
                 CALL.replace(NOTICE, NOTICE * 2), CALL.replace(PORTAL, PORTAL + "?redirect=other")):
        assert connect_recovered_calls([lead], [child], [replace(parent, html=html), portal]) == [lead, child]
    for doc in (replace(portal, stale_if_error=True), replace(portal, source=replace(portal.source, notes="")),
                replace(portal, source=replace(portal.source, layer="fixed"))):
        assert connect_recovered_calls([lead], [child], [parent, doc]) == [lead, child]
    assert len(connect_recovered_calls([lead, lead], [child], [parent, portal])) == 3


def test_single_page_audit_uses_spare_slots_for_a_literal_heading_and_call(pair):
    _, _, child, portal = pair
    body = TITLE + " " + "Research. " * 90 + TERMS + " " + "Overview. " * 90 + "Log in to apply for the school."
    config = RecordAuditConfig(max_chars_per_snippet=290)
    packet = build_evidence_packet(child, [replace(portal, text=body)], [], config)
    docs = [e["text"] for e in packet if e["kind"] == "official_page"]
    assert 1 <= len(docs) <= 3 and all(len(t) <= 290 and t in body for t in docs)
    assert any(TITLE in t for t in docs) and any("Log in to apply" in t for t in docs)
