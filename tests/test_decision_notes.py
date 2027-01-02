from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.application_brief import application_brief
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.decision_evidence import retain_decision_evidence
from research_school_radar.decision_notes import DECISION_KEYS, automatic_notes, decision_quotes
from research_school_radar.extract import sample_candidate
from research_school_radar.models import Page, Source
from research_school_radar.publication_batch import finalize_publication, policy_signature, publication_channel
from research_school_radar.record_audit import (
    RecordAuditConfig, _audit_prompt, _missing_applicant_proof, build_evidence_packet, record_context, reviewed_facts,
)
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_assets import read_static_asset
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_evidence import _official_evidence
from research_school_radar.site_localization import localize_html, read_i18n_contract
from research_school_radar.utils import html_to_text


URL = "https://school.example.edu/summer"
CAP = "Up to 30 applicants will be accepted."
EXP = "Previous research experience is NOT required."
PRIOR = "In 2026, 20 of 100 applicants were admitted."
BUDGET = "There will be no refund of paid tuition fees."
LIMIT = RecordAuditConfig(max_evidence_snippets=18)


@pytest.fixture
def call():
    with evaluation_date(date(2027, 1, 3)):
        yield replace(
            sample_candidate({}), source_layer="1", source_url=URL, registry_id=URL, identity_key="field:2027",
            programme_key="field", application_link=URL, title="Summer School in Applied Mathematics",
            start_date=date(2027, 7, 1), end_date=date(2027, 7, 7), duration_days=7,
            duration_evidence="July 1–7, 2027", deadline=date(2027, 3, 31), deadline_status="open",
            deadline_evidence="Apply by March 31, 2027", fee="EUR 250", fee_eur=250,
            fee_evidence="Tuition is EUR 250.", eligibility="Open to all doctoral students.",
            funding_evidence="", funding_available=False, funding_type=[], funding_scope="",
            evidence_excerpts={}, evidence_sources={}, source_conflicts=[], failed_hard_conditions=[],
        )


def page(row, extra=f"<p>{CAP}</p>"):
    source = Source("Institute", URL, "1", "Europe", "research_training_provider",
                    programme_key=row.programme_key, registry_id=URL, follow_links=False, health_id=URL)
    html = f"<h1>{row.title}</h1><p>{row.duration_evidence}</p><p>{row.deadline_evidence}</p>{extra}"
    return Page(URL, row.title, html_to_text(html), html, source, date(2027, 1, 1))


def intake(row, *pages, config=LIMIT):
    rows = [row]
    retain_decision_evidence(rows, list(pages), config)
    return rows[0]


def test_copy_round_trip_and_audit_scope(call):
    source = page(call, "".join(f"<p>{q}</p>" for q in (CAP, EXP, BUDGET, PRIOR)))
    row = intake(call, source)
    assert row is not call and not call.evidence_excerpts and not call.evidence_sources
    assert DECISION_KEYS == row.evidence_excerpts.keys()
    assert reviewed_facts(row) != reviewed_facts(call)
    loaded = candidate_from_mapping(candidate_to_dict(row))
    assert decision_quotes(loaded) == decision_quotes(row)
    packet = build_evidence_packet(loaded, [source], [], LIMIT)
    assert not _missing_applicant_proof(row, packet)
    assert _missing_applicant_proof(row, [s for s in packet if s["kind"] != "decision_cost"]) == "decision_cost"
    for key, url, quote in decision_quotes(row):
        assert any((x["kind"], x["source_url"], x["text"]) == (key, url, quote) for x in packet)
    context = record_context(row)
    assert set(context["decision_guidance"]) == DECISION_KEYS
    assert "30" in context["decision_guidance"]["decision_places"][1]
    assert "decision_guidance" not in record_context(call)
    assert "decision_places" not in _audit_prompt(record_context(call), [])
    assert "decision_places" in _audit_prompt(context, packet)
    assert publication_channel(call) and publication_channel(call) == publication_channel(row)
    proof = {"policy": policy_signature({}), "approved": [reviewed_facts(loaded)]}
    assert finalize_publication([loaded], {}, previous=proof).visible == [loaded]
    assert not finalize_publication([loaded], {}).visible
    assert not finalize_publication([loaded], {}, previous={
        "policy": proof["policy"], "legacy_public": proof["approved"],
    }).visible
    loaded.evidence_excerpts["decision_places"] = CAP.replace("30", "40")
    assert not finalize_publication([loaded], {}, previous=proof).visible


@pytest.mark.parametrize("language", ["zh", "en"])
def test_bilingual_checklist_and_verbatim_source(call, language):
    row = intake(call, page(call))
    card = next(n for n in application_brief(row) if n["key"] == "places")
    assert card["url"] == URL and "30" in card[language]
    doc = BeautifulSoup(localize_html(
        render_opportunity_detail(row), language=language, page_path="opportunities/school.html",
        root_prefix="../../", i18n=read_i18n_contract(read_static_asset("js/i18n.js")),
    ), "html.parser")
    quote = doc.select_one("#evidence-decision-places blockquote")
    assert quote["cite"] == URL and quote.get_text(strip=True) == CAP
    assert card[language] in doc.get_text()
    assert ("本届名额依据" if language == "zh" else "Places and quotas") in doc.get_text()


@pytest.mark.parametrize("block", [
    f"<nav><p>{CAP}</p></nav>", f"<p hidden>{CAP}</p>", f"<aside><p>{CAP}</p></aside>",
    f"<h2>2026</h2><p>{CAP}</p>", f"<h2>Scholarships</h2><p>{CAP}</p>",
    f"<h2>Track A</h2><p>{CAP}</p>", f"<p>{CAP}</p><p>{CAP}</p>",
    f"<p>{CAP}</p><p>{CAP.replace('30', '28')}</p>", f"<p>{CAP} For members only.</p>",
])
def test_skip_scope_conflicts_and_non_public_blocks(call, block):
    assert intake(call, page(call, block)) is call


def test_skip_untrusted_shared_undated_or_unaffordable_packets(call):
    source = page(call)
    for p in (replace(source, stale_if_error=True), replace(source, url=URL + "/other"),
              replace(source, fetched_at=date(2027, 4, 1)), replace(source, text=""),
              replace(source, source=replace(source.source, programme_key="other")),
              replace(source, source=replace(source.source, follow_links=True))):
        assert intake(call, p) is call
    assert intake(call, source, source) is call
    rows = [call, replace(call, identity_key="other")]
    retain_decision_evidence(rows, [source], LIMIT)
    assert not any(decision_quotes(r) for r in rows)
    for overrides in ({"source_layer": "discovery"}, {"deadline_status": "closed"}, {"source_conflicts": ["dates"]},
                      {"deadline_evidence": "Unmatched"}, {"duration_evidence": "July 1–7"},
                      {"reviewed_call": ("bound", [])}, {"failed_hard_conditions": ["mode"]}):
        row = replace(call, **overrides)
        assert intake(row, source) is row
    for config in (replace(LIMIT, enabled=False), replace(LIMIT, max_chars_per_snippet=20),
                   replace(LIMIT, max_total_evidence_chars=200), replace(LIMIT, max_evidence_snippets=1)):
        assert intake(call, source, config=config) is call


def test_quotes_do_not_fall_back_to_wrong_source_or_rewritten_note(call):
    source = page(call)
    row = intake(call, source)
    for invalid in (replace(row, evidence_sources={"decision_places": URL + "/other"}),
                    replace(row, evidence_excerpts={"decision_places": "Do not check this evidence."})):
        assert not decision_quotes(invalid)
        assert _missing_applicant_proof(invalid, []) == "decision_places"
        assert not any(n["key"] == "places" for n in application_brief(invalid))
    packet = build_evidence_packet(row, [replace(source, text="")], [], LIMIT)
    assert _missing_applicant_proof(row, packet) == "decision_places"


def test_summaries_and_unlinked_or_conflicting_expenses_cannot_supply_notes(call):
    def notes(c):
        return automatic_notes(c, _official_evidence(c))

    assert not notes(replace(call, summary=CAP, eligibility=EXP))
    assert not notes(replace(call, fee_evidence=BUDGET, evidence_sources={"fee": "https://elsewhere.edu/"}))
    assert not notes(replace(call, fee_evidence=BUDGET, funding_evidence="Housing is not provided."))
    assert "cost" in notes(replace(call, fee_evidence=BUDGET))
    assert "selection" in notes(replace(call, eligibility=EXP, evidence_sources={"eligibility": URL}))
    assert not notes(replace(call, eligibility=EXP, evidence_sources={"eligibility": URL},
                             evidence_excerpts={"eligibility": "Not the same quote."}))


def test_editorial_guidance_wins(monkeypatch, call):
    row = intake(call, page(call))
    monkeypatch.setattr("research_school_radar.application_brief.reviewed_notes",
                        lambda _: {"places": ("Verified quota", "已核对名额", URL)})
    assert [n["zh"] for n in application_brief(row) if n["key"] == "places"] == ["已核对名额"]
