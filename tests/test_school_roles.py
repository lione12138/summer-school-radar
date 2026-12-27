from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.discovery_content import discovery_overrides, prepare_discovery_page
from research_school_radar.discovery_input import verified_discovery_claims
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_detail import render_opportunity_detail


DAY = date(2026, 12, 28)
AUDIENCE = "postgraduate students in the history of education with an interest in the history of archives"
TEACHING = ("Invited scholars will give lectures and workshops on archival research. "
            "There will be opportunities for students to discuss their dissertation projects with other doctoral students.")
TEAM = "Local organisers: Ana Ruiz García, Inés Vera, Thomas James."
FEE = "Participation in the conference is free of charge ."
OFFER = ("Accommodation and meals will be provided, but delegates will have to cover the cost for their travel to Porto. "
         "ABC travel bursaries are available to students from low-GDP countries.")
CALL = f"""<main><h1>2027 History of Education Doctoral Summer School</h1>
<p>Summer School Dates: 30 June – 3 July 2027 Venue: North University, Porto, Portugal
Call for Applications Application deadline: 31 December 2026</p>
<p>This conference invites applications from {AUDIENCE}. {TEACHING}</p>
<p>The summer school is organised at North University. The conference is supported by Research Institute.</p>
<p>Up to twenty students may participate. {FEE} {OFFER} Please check the application form.</p>
<p>Tutors: Alice Smith.</p><p>{TEAM}</p>
<p>Contact: office@example.edu regarding travel, accommodation and venue.</p></main>"""


def _page(html):
    source = Source("Publisher", "https://example.edu/call", "discovery", "global", "search_result")
    return prepare_discovery_page(Page(source.url, source.name, "", html, source, DAY))


def test_dated_doctoral_call_preserves_local_role_teaching_and_financial_scope():
    page = _page(CALL)
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(page, {}), {})
    assert row.organizer == row.evidence_excerpts["organizer"] == TEAM
    assert row.evidence_sources["organizer"] == page.url
    assert row.eligibility == AUDIENCE
    assert row.summary == TEACHING
    assert row.fee_eur == 0 and row.fee_evidence == FEE
    assert row.funding_type == ["accommodation support", "meals", "bursary"]
    assert row.funding_available and row.funding_evidence == row.funding_scope == OFFER
    assert all(quote in page.text for quote in (row.organizer, row.summary, row.eligibility, row.fee_evidence, OFFER))
    assert not row.failed_hard_conditions and not row.discovery_verified


def test_local_organizers_require_verbatim_credit_on_the_source():
    page = _page(CALL)
    with evaluation_date(DAY):
        row = extract_candidate(page, {})
        packet = build_evidence_packet(row, [page], [], RecordAuditConfig())
        html = render_opportunity_detail(replace(row, discovery_verified=True))
    assert "当地组织者：Ana Ruiz" in html and "detail.organizer.evidence" in html
    claims = {}
    for field, text in (("official_source", page.title), ("research_training", TEACHING),
                        ("application_link", "Call for Applications Application deadline")):
        item = next(i for i in packet if i["kind"] == "official_page" and text in i["text"])
        claims[field] = {"verified": True, "quote": text, "evidence_ids": [item["id"]]}
    payload = {"verdict": "pass", "discovery_verification": claims}
    assert verified_discovery_claims(payload, packet, row)
    assert not verified_discovery_claims(payload, packet, replace(row, organizer="Research Institute"))
    clipped = [{**i, "text": i["text"].replace(TEAM, "")} for i in packet]
    assert not verified_discovery_claims(payload, clipped, row)


def test_other_school_and_official_variations_do_not_require_a_known_name_or_country():
    team = "Local organizer: Ana Ruiz-García."
    teaching = TEACHING.replace("give", "deliver").replace("dissertation", "thesis")
    offer = OFFER.replace("ABC travel", "Travel").replace("low-GDP", "low-income")
    page = _page(CALL.replace("Summer School", "Winter School").replace(TEAM, team)
                 .replace(TEACHING, teaching).replace(OFFER, offer))
    fields = discovery_overrides(page)
    assert fields["organizer"] == team and fields["summary"] == teaching
    assert fields["funding_evidence"] == offer


@pytest.mark.parametrize("replacement", [
    "", "Local contacts: Ana Ruiz García.", "Local organisers: Ana Ruiz García, ana@example.edu.",
    "Local organisers: Research Committee.",
    f'<span style="display:none">{TEAM}</span>', f"{TEAM}</p><p>Local organizers: Thomas Jones.",
])
def test_publisher_sponsor_venue_tutors_and_contacts_are_not_organizers(replacement):
    fields = discovery_overrides(_page(CALL.replace(TEAM, replacement)))
    assert not fields["organizer"] and "organizer_evidence" not in fields


def test_existing_institutional_credit_takes_precedence():
    fields = discovery_overrides(_page(CALL.replace("organised at", "organised by")))
    assert fields["organizer"] == "North University" and "organizer_evidence" not in fields


def test_teaching_is_not_borrowed_from_an_unrelated_paragraph():
    fields = discovery_overrides(_page(CALL.replace(TEACHING, f"</p><p>{TEACHING}")))
    assert fields["eligibility"] == AUDIENCE and fields.get("summary") != TEACHING


@pytest.mark.parametrize("altered", [
    CALL.replace("Doctoral Summer School", "Summer School"),
    CALL.replace(AUDIENCE, "the public"),
    CALL.replace("Call for Applications", "Call for Applications. Other call for applications."),
    CALL.replace("</main>", "<p>Other school dates: 5–7 July 2027</p></main>"),
])
def test_doctoral_team_and_teaching_require_one_call_with_graduate_audience(altered):
    fields = discovery_overrides(_page(altered))
    assert not fields["organizer"] and fields.get("summary") != TEACHING


@pytest.mark.parametrize("altered", [
    CALL.replace(FEE, f"Only for selected students. {FEE}"),
    CALL.replace(FEE, f"{FEE} {FEE}"),
    CALL.replace(FEE, f"{FEE}</p><p>"),
    CALL.replace(OFFER, f"{OFFER} Travel is reimbursed."),
    CALL.replace(OFFER, f"{OFFER} Registration costs €500."),
    CALL.replace(OFFER, f"{OFFER} This applies to domestic students only."),
])
def test_conflicting_or_unrelated_financial_claims_do_not_confirm_the_offer(altered):
    page = _page(altered)
    fields = discovery_overrides(page)
    assert fields["source_conflicts"] and "funding_evidence" not in fields
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(page, {}), {})
    assert row.source_conflicts and row.failed_hard_conditions
