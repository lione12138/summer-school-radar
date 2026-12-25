"""One public call with multiple separately named routes must stay separated."""
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar import linked_programme
from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.discovery_input import verified_discovery_claims
from research_school_radar.evidence import document_key
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.publication import is_display_candidate
from research_school_radar.rank import rank_candidates
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, run_record_audit
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_paths import candidate_detail_filename
from test_application_tracks import A, B, HEADER, HTML, LINKS, URL, page
from test_record_audit import StubClient


SCHOOL = "https://science.example.edu/summer-school/"
DAY = date(2027, 12, 9)
INTRO = "The Highlands Summer School is a collaboration between local research institutes."
LAB = "Each fellow will be allocated a faculty member. Fellows perform experiments in the laboratory."
BENEFITS = "Every selected fellow receives a stipend and fully funded student accommodation in Bern."
HOME = f"""<title>Summer School</title><main><h1>Highlands Summer School</h1>
<p>Call Now Open Closes 10 January <a href="/how-to-apply/">How to Apply</a></p>
<p>{INTRO}</p><h3>Research Project</h3><p>{LAB}</p><p>Mountain Track and Coastal Track</p>
<h3>Benefits</h3><p>{BENEFITS}</p></main>"""
BACK = '<a href="/summer-school/">Summer School</a>'
FORM = HTML.replace("</main>", BACK + "</main>")


@pytest.fixture(autouse=True)
def frozen():
    with evaluation_date(DAY):
        yield


def landing(html=HOME):
    source = Source("Discovery", SCHOOL, "discovery", "global", "search_result")
    return prepare_discovery_page(Page(SCHOOL, "", "", html, source, DAY))


def complete(parent, child):
    pages = [parent, child]
    raw = [row for p in pages if (row := extract_candidate(p, {}))]
    return linked_programme.complete_editions(pages, raw, {}, limit=0)


def test_undated_banner_and_official_instructions_recover_distinct_stable_editions(monkeypatch):
    seen = []

    def fetch(source, *, exact_path):
        seen.append((source.url, exact_path))
        return page(FORM)

    monkeypatch.setattr(linked_programme, "fetch_discovery_page", fetch)
    parent = landing()
    assert not linked_programme.complete_editions([parent], [], {}, limit=0).candidates
    result = linked_programme.complete_editions([parent], [], {}, limit=1)
    assert seen == [(URL, True)] and result.attempt_log == [URL]
    assert result.evidence == [page(FORM)]
    rows = rank_candidates([apply_hard_filters(c, {}) for c in result.candidates], profile={})
    assert len(rows) == 2
    assert all(not c.failed_hard_conditions and not is_display_candidate(c) for c in rows)
    assert all(c.source_url == SCHOOL and c.application_link == URL for c in rows)
    assert all(c.deadline == date(2028, 1, 10) and c.application_opens == date(2027, 12, 1) for c in rows)
    assert {c.duration_days for c in rows} == {33, 49}
    assert all(not c.sessions and c.mode == "in-person" and c.location == "Bern" for c in rows)
    assert len({candidate_detail_filename(c) for c in rows}) == len({c.programme_key for c in rows}) == 2
    reverse = (HEADER + B + A + LINKS).replace("</main>", BACK + "</main>")
    replay = complete(parent, page(reverse))
    assert not replay.attempt_log
    assert {c.title: c.identity_key for c in rows} == {c.title: c.identity_key for c in replay.candidates}


def claims(packet):
    def cite(quote):
        row = next(item for item in packet if quote in item["text"] and item["kind"] == "official_page")
        return {"evidence_ids": [row["id"]], "quote": quote, "verified": True}

    return {"verdict": "pass", "issues": [], "discovery_verification": {
        "research_training": cite(LAB), "official_source": cite(INTRO),
        "application_link": cite(next(s["text"].split("Application Link ")[-1]
                                      for s in packet if "Track Link" in s["text"])),
    }}


def test_audit_never_sees_another_track_even_with_page_wide_model_output():
    pages = [landing(), page(FORM)]
    rows = complete(*pages).candidates
    assert len(rows) == 2
    shared = frozenset((True, document_key(p.url)) for p in pages)
    ai = [{"page_url": URL, "source_layer": "discovery",
           "llm_extraction": {"fee": {"resolved_evidence_texts": ["unassigned ticket"]}}}]
    config = RecordAuditConfig()
    for row in rows:
        packet = build_evidence_packet(row, pages, ai, config, shared_docs=shared)
        docs = {p.url: p.text for p in pages}
        snippets = [s for s in packet if s["kind"] == "official_page"]
        assert all(s["text"] in docs[s["source_url"]] for s in snippets)
        foreign = "Coastal Track" if "Mountain" in row.title else "Mountain Track"
        assert foreign not in row.eligibility
        assert not any(foreign in s["text"] or "unassigned" in s["text"] for s in packet)
        payload = claims(packet)
        assert verified_discovery_claims(payload, packet, row)
        longer = claims(packet)
        longer["discovery_verification"]["application_link"]["quote"] = row.evidence_excerpts["application_instructions"]
        assert verified_discovery_claims(longer, packet, row)
        longer["discovery_verification"]["application_link"]["quote"] = row.evidence_excerpts["track_heading"]
        assert not verified_discovery_claims(longer, packet, row)
        generic = claims(packet)
        generic["discovery_verification"]["application_link"] = {
            "evidence_ids": [next(s["id"] for s in packet if row.deadline_evidence in s["text"])],
            "quote": row.deadline_evidence, "verified": True,
        }
        assert not verified_discovery_claims(generic, packet, row)
        assert not verified_discovery_claims(payload, packet[:1], row)
        [audit] = run_record_audit([row], pages, client=StubClient(payload), config=config, evidence_candidates=rows)
        assert audit["discovery_verified"] and not audit["gate_publication"]
        for invalid in ([pages[0]], [pages[0], replace(pages[1], stale_if_error=True)],
                        [pages[0], page(FORM.replace("4 July", "5 July", 1))]):
            evidence = build_evidence_packet(row, invalid, [], config)
            assert not verified_discovery_claims(payload, evidence, row)


def test_explicit_onsite_research_routes_without_shared_financial_terms():
    home = HOME.replace(INTRO, "The Highlands Summer School is hosted by Eastern University.")
    home = home.replace(BENEFITS, "").replace(
        LAB, "All participants attend in-person research projects in Florence. They work on field surveys.")
    form = FORM.replace("h3>", "h2>").replace("h4>", "h3>").replace("Am I eligible?", "Eligibility criteria")
    form = form.replace("Full attendance is a firm requirement", "Mandatory attendance")
    form = form.replace("students.</p>", "undergraduate students in computational biology.</p>", 1)
    result = complete(landing(home), page(form))
    assert len(result.candidates) == 2
    for row in result.candidates:
        assert row.funding_available is None and not row.funding_type and not row.funding_evidence
        assert row.fee_eur is None and row.location == "Florence" and row.mode == "in-person"
        assert row.organizer == "Eastern University" and row.target_level == "Undergraduate"
        assert not apply_hard_filters(row, {}).failed_hard_conditions
        assert not is_display_candidate(row)


def test_independent_sibling_edit_does_not_change_the_other_route():
    first, second = complete(landing(), page(FORM)).candidates
    revised = page(FORM.replace("4 July", "5 July"))
    updated = complete(landing(), revised).candidates
    assert updated[0].duration_days == first.duration_days - 1
    assert updated[0].identity_key == first.identity_key
    assert updated[1] == second


def test_shared_instructions_alone_cannot_supply_a_generic_first_interval():
    child = page(FORM.replace("Am I eligible?", "Eligibility criteria"))
    row = extract_candidate(child, {})
    result = linked_programme.complete_editions([child], [row] if row else [], {}, limit=0)
    assert child.url in result.scoped_urls
    assert not result.candidates


@pytest.mark.parametrize("parent,child", [
    (HOME.replace("10 January", "11 January"), FORM),
    (HOME.replace("Call Now Open", "Applications closed"), FORM),
    (HOME.replace("Call Now Open", "Online only. Call Now Open"), FORM),
    (HOME.replace("receives a stipend", "may receive a stipend"), FORM),
    (HOME.replace("receives a stipend", "receives a competitive stipend"), FORM),
    (HOME.replace("<h3>Benefits", "<h3>Mountain Track benefits"), FORM),
    (HOME.replace("<h3>Research Project", "<h3>Coastal Track only"), FORM),
    (HOME.replace("<h3>Benefits", "<h3>For local applicants only"), FORM),
    (HOME.replace("10 January", "10 January 2026"), FORM),
    (HOME, FORM.replace("1 December 2027", "12 December 2027")),
    (HOME, FORM.replace(BACK, "")), (HOME, FORM.replace("Highlands", "Coast")),
    (HOME, FORM.replace("4 July", "5 July", 1)),
    (HOME, FORM.replace("2028 Call", "2029 Call")),
    (HOME, FORM.replace("Deadline: 10", "Deadline: 11")),
    (HOME, FORM.replace(BACK, '<a href="https://other.edu/summer-school/">Summer School</a>')),
])
def test_unconfirmed_pairs_do_not_leave_a_publishable_first_range(parent, child):
    result = complete(landing(parent), page(child))
    assert not any(c.identity_key or not apply_hard_filters(c, {}).failed_hard_conditions for c in result.candidates)
