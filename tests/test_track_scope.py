"""A referral on a two-track form belongs only to its explicitly named destination."""
from dataclasses import replace

import pytest

from research_school_radar.application_conditions import application_conditions
from research_school_radar.application_requirements import requirements
from research_school_radar.discovery_input import verified_discovery_claims
from research_school_radar.evidence import document_key, required_page_quotes
from research_school_radar.linked_tracks import split_tracks, track_windows
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_evidence import _official_evidence
from research_school_radar.track_scope import validated_track_scope
from test_application_tracks import A, B, URL, page
from test_linked_tracks import DAY, FORM, HOME, claims, landing


QUESTION = "Is my country eligible?"
QUOTE = ("If your country is not on this list, please apply to the Mountain Track instead "
         "— it has no country restriction.")
PARA = f"<p>{QUOTE}</p>"
SIBLING = B.replace("<p>Coastal", f"<h4>{QUESTION}</h4><p>Coastal").replace(
    "<p>Students", f"<p>Peru · Kenya · Thailand</p>{PARA}<h4>What year of study?</h4><p>Students")
FORM_WITH_SCOPE = FORM.replace(B, SIBLING)


def test_named_account_link_stays_on_the_verified_route():
    a, b = split_tracks(landing(), page(FORM), {})
    for row in (a, b):
        name = row.title.split(" – ")[-1]
        link = f"Link to the {name} application click here >>> {name} Link"
        text = (f"{name} Application Link First you need to create a u:account to access the portal and submit "
                "your application. You will be able to access and edit your application until the submission "
                "deadline, using your u:account credentials. Please follow the instructions on how to create a "
                "u:account here: How to Apply for a position After your u:account has been created you can start "
                f"your application at the link below. {link}")
        quotes = {**row.evidence_excerpts, "application_instructions": text, "application_link": link}
        candidate = replace(row, discovery_verified=True, evidence_excerpts=quotes)
        evidence = {"application_instructions": {"text": text, "url": URL}}
        item, = requirements(candidate, evidence, "")
        assert item["key"] == "documents" and item["url"] == URL
        assert all(f"{name} Link" in item[k] for k in ("en", "zh"))
        assert not validated_track_scope(candidate)
        for change in (
            {"identity_key": ""}, {"discovery_verified": False}, {"programme_key": ""},
            {"evidence_excerpts": {**quotes, "application_link": "Other Link"}},
            {"evidence_sources": {**row.evidence_sources, "application_link": HOME}},
        ):
            assert not requirements(replace(candidate, **change), evidence, "")
        for invalid in (text + " Except returning students.", text.replace(name, "Other")):
            wrong = replace(candidate, evidence_excerpts={**quotes, "application_instructions": invalid})
            assert not requirements(wrong, {"application_instructions": {"url": URL, "text": invalid}}, "")


@pytest.fixture(autouse=True)
def frozen():
    with evaluation_date(DAY):
        yield


@pytest.mark.parametrize("order", [A + SIBLING, SIBLING + A])
def test_only_the_named_track_owns_the_complete_referral(order):
    school, form = landing(), page(FORM_WITH_SCOPE.replace(A + SIBLING, order))
    rows = split_tracks(school, form, {})
    target = next(r for r in rows if "Mountain" in r.title)
    sibling = next(r for r in rows if "Coastal" in r.title)
    original, other = split_tracks(school, page(FORM), {})
    assert sibling == other
    assert "track_scope" not in sibling.evidence_excerpts
    assert target.eligibility == original.eligibility and target.identity_key == original.identity_key
    assert target.evidence_excerpts == {**original.evidence_excerpts, "track_scope": QUOTE}
    assert target.evidence_sources == {**original.evidence_sources, "track_scope": URL}
    assert (URL, QUOTE) in required_page_quotes(target)
    assert not validated_track_scope(target)
    assert validated_track_scope(replace(target, discovery_verified=True)) == URL
    assert not validated_track_scope(replace(sibling, discovery_verified=True))
    assert "track_scope" not in _official_evidence(target)
    verified = replace(target, discovery_verified=True)
    assert _official_evidence(verified)["track_scope"]["url"] == URL
    assert application_conditions(verified).access == ("worldwide",)
    assert "worldwide" not in application_conditions(replace(sibling, discovery_verified=True)).access

    pages = [school, form]
    shared = frozenset((True, document_key(p.url)) for p in pages)
    for row, forbidden in [(target, ("Coastal Track", "Peru", "following countries")),
                           (sibling, ("Mountain Track", "no country restriction"))]:
        packet = build_evidence_packet(row, pages, [], RecordAuditConfig(), shared_docs=shared)
        assert all(not any(s in item["text"] for s in forbidden) for item in packet)
        verdict = claims(packet)
        assert verified_discovery_claims(verdict, packet, row)
        if row is target:
            trimmed = [item for item in packet if QUOTE not in item["text"]]
            assert len(trimmed) == len(packet) - 1
            assert not verified_discovery_claims(verdict, trimmed, row)
            assert not track_windows(row, [school, page(FORM)], 1000)
            assert not track_windows(row, [school, replace(form, stale_if_error=True)], 1000)


@pytest.mark.parametrize("before,after", [
    (QUESTION, "Who should supply references?"),
    (QUOTE, QUOTE.replace("Mountain Track", "Mountain")),
    (QUOTE, QUOTE.replace("Mountain Track", "Coastal Track")),
    (QUOTE, QUOTE.replace("Mountain Track", "Unknown Track")),
    (QUOTE, QUOTE.replace("no country", "a country")),
    (QUOTE, QUOTE + " Except nonresidents."),
    (PARA, PARA + PARA),
    (PARA, f"<p hidden>{QUOTE}</p>"),
    (PARA, f'<aside>{PARA}</aside>'),
    (PARA, f'<div style="display:none">{PARA}</div>'),
    (PARA, "<p>In previous years:</p>" + PARA),
    (PARA, PARA + "<p>Only citizens can apply.</p>"),
    ("Applicants must be enrolled", "Applicants must be residents of Switzerland and must be enrolled"),
    ("<p>Peru", "<p>Mountain Track is restricted to local students.</p><p>Peru"),
])
def test_doubt_about_the_exception_leaves_existing_routes_intact(before, after):
    rows = split_tracks(landing(), page(FORM_WITH_SCOPE.replace(before, after)), {})
    assert len(rows) == 2
    assert all("track_scope" not in r.evidence_excerpts for r in rows)


def test_conflicting_landing_page_or_misassigned_evidence_never_qualifies():
    form = page(FORM_WITH_SCOPE)
    home = HOME.replace("</main>", "<p>Mountain Track is open only to local applicants.</p></main>")
    rows = split_tracks(landing(home), form, {})
    assert len(rows) == 2 and all("track_scope" not in c.evidence_excerpts for c in rows)
    row, other = split_tracks(landing(), form, {})
    row = replace(row, discovery_verified=True)
    assert validated_track_scope(row) == URL
    for key in ("track_heading", "track_scope", "eligibility", "application_instructions"):
        assert not validated_track_scope(replace(row, evidence_sources={**row.evidence_sources, key: row.source_url}))
    for changed in (
        {"source_layer": "1"}, {"title": other.title}, {"identity_key": other.identity_key},
        {"programme_key": other.programme_key}, {"source_conflicts": ["eligibility"]},
        {"application_link": "https://other.example.edu/how-to-apply/"},
        {"eligibility": "Limited to citizens."},
        {"evidence_excerpts": {**row.evidence_excerpts, "eligibility_2": "Restricted to citizens."}},
        {"evidence_excerpts": {**row.evidence_excerpts, "track_heading": other.evidence_excerpts["track_heading"]}},
        {"evidence_excerpts": {**row.evidence_excerpts, "track_scope": QUOTE.replace("Mountain", "Coastal")}},
    ):
        assert not validated_track_scope(replace(row, **changed))
