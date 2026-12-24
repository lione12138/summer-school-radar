"""Regression cases for evidence ownership across ranking, AI and record audit."""

from dataclasses import replace
from datetime import date

import pytest
from test_ai_home import PROFILE, _field
from test_record_audit import StubClient, _candidate, _page

from research_school_radar.ai_home import merge_ai_for_homepage
from research_school_radar.rank import dedupe_approved, rank_candidates
from research_school_radar.record_audit import (
    RecordAuditConfig, audit_key, build_evidence_packet, filter_display_candidates_by_audit, run_record_audit,
)
from research_school_radar.site_detail import render_opportunity_detail


def _missing_fee(**changes):
    c = replace(_candidate(), fee="", fee_eur=None, fee_evidence="", funding_evidence="")
    return replace(c, **changes)


def _fee_item(url, **metadata):
    return {"page_url": url, "llm_extraction": {"fee": _field("EUR 80", "Participation fee EUR 80.")}, **metadata}


@pytest.mark.parametrize("key", ["identity", "url", "similarity"])
@pytest.mark.parametrize("reverse", [True, False])
def test_discovery_never_donates_or_absorbs_trusted_facts(key, reverse):
    fixed = _missing_fee(identity_key="catalogue:42" if key == "identity" else "")
    url = fixed.source_url if key != "similarity" else "https://example.org/other"
    search = replace(fixed, source_url=url, application_link=url, source_layer="discovery",
                     deadline=None, deadline_status="uncertain", fee="EUR 80", fee_eur=80,
                     fee_evidence="Participation fee EUR 80.")
    ranked = rank_candidates([fixed, search] if reverse else [search, fixed], profile=PROFILE)
    assert len(ranked) == 2
    assert fixed.fee_eur is None and search.deadline is None
    assert audit_key(fixed) != audit_key(search)
    rejected = [{"audit_key": audit_key(search), "gate_publication": True}]
    assert filter_display_candidates_by_audit(ranked, rejected) == [fixed]


def test_approved_discovery_duplicates_keep_a_whole_record():
    fixed = _candidate()
    search = replace(fixed, source_layer="discovery", discovery_verified=True, fee="EUR 80", fee_eur=80)
    sibling = replace(search, identity_key="sibling", title="Different winter school", start_date=date(2099, 9, 1))
    assert dedupe_approved([search, sibling, fixed]) == [sibling, fixed]
    assert fixed.fee_eur == 0


def test_evidence_matching_preserves_csha_opaque_queries():
    one, two = ["https://example.org/?content/" + number for number in ("2964", "3046")]
    course = _missing_fee(source_url=one, application_link=one)
    other = replace(course, source_url=two, application_link=two, identity_key="other")
    pages = [replace(_page(), url=url, text="Registration fee for course " + url) for url in (one, two)]
    packet = build_evidence_packet(course, pages, [_fee_item(two)], RecordAuditConfig(max_evidence_snippets=20))
    assert {snippet["source_url"] for snippet in packet} == {one}
    assert any(snippet["kind"] == "official_page" for snippet in packet)
    assert audit_key(course) != audit_key(replace(other, identity_key=""))
    assert len(rank_candidates([course, replace(other, identity_key="")])) == 2
    sibling = replace(other, source_layer="discovery", discovery_verified=True)
    assert dedupe_approved([course, sibling]) == [course, sibling]
    result = merge_ai_for_homepage([replace(course, identity_key="one"), other], [_fee_item(one)], PROFILE)
    assert {c.source_url: c.fee_eur for c in result} == {one: 80, two: None}


@pytest.mark.parametrize("order", [("row1", "row2"), ("row2", "row1")])
def test_unscoped_catalogue_evidence_is_not_assigned_to_individual_rows(order):
    candidates = [_missing_fee(identity_key=key) for key in order]
    items = [_fee_item(candidates[0].source_url)]
    copies = merge_ai_for_homepage(candidates, items, PROFILE)
    assert {c.identity_key: c.fee_eur for c in copies} == {"row1": None, "row2": None}
    results = run_record_audit(candidates, [_page("Registration fee EUR 80 for one course")], ai_items=items,
                               client=StubClient({"verdict": "pass", "issues": []}), config=RecordAuditConfig())
    assert all(r["evidence"] for r in results)
    assert not any("EUR 80" in e["text"] for r in results for e in r["evidence"])


def test_audit_excludes_catalogue_even_when_only_one_row_reaches_the_gate():
    row = _missing_fee(identity_key="eligible")
    hidden = replace(row, identity_key="hidden", failed_hard_conditions=["online-only"])
    [audit] = run_record_audit([row], [_page("Participation fee EUR 80.")], evidence_candidates=[row, hidden],
                               ai_items=[_fee_item(row.source_url)], client=StubClient({"verdict": "pass", "issues": []}),
                               config=RecordAuditConfig())
    assert audit["evidence"] and all("EUR 80" not in e["text"] for e in audit["evidence"])


def test_discovery_items_cannot_enrich_a_trusted_record_or_its_audit():
    c = _missing_fee()
    item = _fee_item(c.source_url, source_name="Discovery: School")
    [display] = merge_ai_for_homepage([c], [item], PROFILE)
    assert display.fee_eur is None
    p = _page("Registration fee EUR 80 for this school")
    p.source.layer = "discovery"
    packet = build_evidence_packet(c, [p], [item], RecordAuditConfig())
    assert all("EUR 80" not in e["text"] for e in packet)


@pytest.mark.parametrize("reverse", [True, False])
def test_reposted_application_link_does_not_hide_the_original_discovery_page(reverse):
    url = "https://institute.edu/school/"
    partner = "https://partner.edu/news/"
    school = _missing_fee(source_layer="discovery", source_url=url + "?utm_source=referral",
                          application_link=url, identity_key="")
    referral = replace(school, source_url=partner, title="Partner repost", application_link=url)
    original = _page("Hosted by the institute. Registration is free. Apply on this page.")
    original.url = school.source_url
    original.source = replace(original.source, layer="discovery", url=original.url)
    rows = [referral, school] if reverse else [school, referral]
    audited = run_record_audit(rows, [original], client=StubClient({"verdict": "pass", "issues": []}),
                               config=RecordAuditConfig())
    pages = {row["source_url"]: [e["source_url"] for e in row["evidence"] if e["kind"] == "official_page"]
             for row in audited}
    assert pages == {original.url: [original.url], partner: []}

    # Two rows actually extracted from the same page are still ambiguous.
    sibling = replace(school, title="Another call", source_url=url)
    [result] = run_record_audit([school], [original], evidence_candidates=[school, sibling, referral],
                                client=StubClient({"verdict": "pass", "issues": []}), config=RecordAuditConfig())
    assert not any(e["kind"] == "official_page" for e in result["evidence"])


def test_explicit_organizing_institutions_survive_competing_application_windows():
    page = _page(("Application fee registration and deadlines. " * 90) + " University departments. " * 45
                 + "Organizing Institutions North Institute and South University. Program details.")
    packet = build_evidence_packet(_candidate(), [page], [], RecordAuditConfig())
    assert any(e["kind"] == "official_page" and "North Institute and South University" in e["text"]
               for e in packet)


def test_supplemental_ai_fee_keeps_original_dates_and_moves_only_fee_evidence():
    payment = "https://example.org/payment"
    schedule = "https://example.org/schedule"
    c = _missing_fee(application_link=payment, duration_evidence="Five days in August.",
                     evidence_sources={"duration": schedule, "fee": "https://example.org/outdated"})
    [display] = merge_ai_for_homepage([c], [_fee_item(payment)], PROFILE)
    assert display.duration_evidence == c.duration_evidence
    assert display.fee_eur == 80
    assert c.fee_eur is None and c.evidence_sources["fee"] != payment
    packet = build_evidence_packet(display, [], [], RecordAuditConfig())
    origins = {e["kind"]: e["source_url"] for e in packet}
    assert origins["duration_evidence"] == schedule and origins["fee_evidence"] == payment


def test_unaccepted_ai_fee_cannot_supply_evidence_for_a_different_price():
    c = replace(_candidate(), fee="EUR 350", fee_eur=350, fee_evidence="")
    [display] = merge_ai_for_homepage([c], [_fee_item(c.source_url)], PROFILE)
    assert display.fee_eur == c.fee_eur and display.fee_evidence == ""


def test_no_ai_overwrite_of_unresolved_fee_tiers_or_unchanged_deadline_evidence():
    c = _missing_fee(fee="EUR 80 for members, EUR 900 otherwise", fee_evidence="Members only.",
                     deadline_status="uncertain", deadline_evidence="Official deadline July 1, 2099.")
    item = _fee_item(c.source_url)
    item["llm_extraction"]["application_deadline"] = _field(c.deadline.isoformat(), "July 1, 2099.")
    [display] = merge_ai_for_homepage([c], [item], PROFILE)
    assert (display.fee, display.fee_evidence, display.fee_eur) == (c.fee, c.fee_evidence, None)
    assert display.deadline_evidence == c.deadline_evidence


def test_trusted_merge_takes_fee_text_and_provenance_together():
    c = _missing_fee(fee="TBA", fee_evidence="Prices pending.", evidence_sources={"fee": "https://example.org/old"})
    url = "https://example.org/registration"
    donor = replace(c, source_url=url, application_link=url, deadline=None, deadline_status="uncertain",
                    mode="uncertain", fee="EUR 80", fee_eur=80, fee_evidence="Fee EUR 80.", evidence_sources={})
    [merged] = rank_candidates([c, donor])
    assert merged.source_url == c.source_url
    assert (merged.fee, merged.fee_eur, merged.fee_evidence) == ("EUR 80", 80, "Fee EUR 80.")
    packet = build_evidence_packet(merged, [], [], RecordAuditConfig())
    assert next(e["source_url"] for e in packet if e["kind"] == "fee_evidence") == url


@pytest.mark.parametrize("field", ["deadline", "duration_days", "fee", "funding_available", "fee_evidence"])
def test_detail_and_audit_cite_the_same_official_subpage(field):
    url = "https://example.org/evidence/" + field
    c = replace(_candidate(), evidence_sources={field: url}, deadline_evidence="Apply before July 1.",
                duration_evidence="Five days in August.", fee_evidence="Free.", funding_evidence="No grants.")
    packet = build_evidence_packet(c, [], [], RecordAuditConfig())
    label = field.split("_")[0] + "_evidence"
    assert next(e["source_url"] for e in packet if e["kind"] == label) == url
    assert f'href="{url}"' in render_opportunity_detail(c)
