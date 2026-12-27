"""Discovery requests keep their own attribution even when the final document is shared."""
from dataclasses import replace
from datetime import date
import json

import pytest

from research_school_radar import cli
from research_school_radar.discovery_input import discovery_inputs
from research_school_radar.models import Page, Source
from research_school_radar.run_date import evaluation_date
from research_school_radar.search import SearchResult


DAY = date(2026, 12, 26)
TITLE = "Institute Summer School 2027"
ROOT = "https://school.edu/phd-summer-school"
DIRECT = ROOT + ".html"
MIRROR = "https://other.edu/summer-school"
BODY = f"{TITLE}. In-person training in physics. Dates: July 4–10, 2027. Application deadline: January 20, 2027."
HTML = f"<main><h1>{TITLE}</h1><p>{BODY}</p></main>"


def registered(url=ROOT):
    src = Source("Institute", url, "1.5", "global", "research_training_provider", follow_links=False)
    page = Page(url, TITLE + " - Institute", BODY, HTML, src, DAY)
    row = replace(cli.sample_candidate({}), source_url=url, registry_id=src.source_id, source_layer=src.layer,
                  title=TITLE)
    return page, row


def search(url=DIRECT, requested=None):
    src = Source("A different search title", requested or url, "discovery", "", "search_result")
    return Page(url, TITLE, BODY, HTML, src, DAY)


@pytest.mark.parametrize("fixed,final", [
    (ROOT, DIRECT), (ROOT, ROOT + ".htm"), (DIRECT, ROOT), (ROOT + ".htm", ROOT), (ROOT, ROOT),
])
def test_identical_institutional_document_matches_using_extracted_name_and_final_url(fixed, final):
    page, row = registered(fixed)
    fetched = [search(final, MIRROR), search(final)]
    assert discovery_inputs(fetched, [page], [row]) == ([], {MIRROR, final})


def test_no_trust_transfer_from_stale_pages_ambiguous_catalogues_or_unrelated_titles():
    page, row = registered()
    hit = search()
    for fixed, records in (
        ([], [row]), ([page], []), ([page], [row, row]),
        ([replace(page, stale_if_error=True)], [row]),
        ([replace(page, html=HTML + " ")], [row]),
        ([replace(page, catalogue_links=((ROOT, TITLE, 2027),))], [row]),
        ([page], [replace(row, title="Another Summer School")]),
        ([page], [replace(row, registry_id="other")]),
        ([page], [replace(row, source_layer="discovery")]),
        ([replace(page, source=hit.source)], [row]),
    ):
        assert discovery_inputs([hit], fixed, records) == ([hit], set())
    for modified in (replace(hit, title="Other course"), replace(hit, stale_if_error=True),
                     replace(hit, html=""), replace(hit, catalogue_links=((ROOT, TITLE, 2027),))):
        assert discovery_inputs([modified], [page], [row]) == ([modified], set())


def test_opaque_identifiers_and_other_paths_are_not_merged():
    page, row = registered()
    hits = [search(url) for url in (
        DIRECT + "?track=1", DIRECT + "?track=2", DIRECT + "?utm_source=web",
        DIRECT + "#course", DIRECT + "#course2", DIRECT + "/", ROOT + ".php",
        ROOT + "/index.html", ROOT + "-2028.html", DIRECT.replace("school.edu", "other.edu"),
        DIRECT.replace("phd", "PhD"), DIRECT.replace("https:", "http:"),
    )]
    assert discovery_inputs(hits, [page], [row]) == (hits, set())
    for requested in (MIRROR + "#track", MIRROR + "?section=one"):
        hit = search(DIRECT, requested)
        assert discovery_inputs([hit], [page], [row]) == ([hit], set())


@pytest.mark.parametrize("known", [True, False])
def test_cli_keeps_redirects_and_rechecks_but_extracts_each_new_destination_once(monkeypatch, tmp_path, known):
    page, row = registered()
    config = tmp_path / "config"
    config.mkdir()
    (config / "profile.yaml").write_text("{}", encoding="utf-8")
    (config / "queries.yaml").write_text(json.dumps({
        "queries": {"region": ["summer school"]},
        "recheck_windows": [{"start": str(DAY), "end": str(DAY), "urls": [DIRECT]}],
    }), encoding="utf-8")
    monkeypatch.setattr(cli, "_load_sources", lambda *_: [page.source])
    monkeypatch.setattr(cli, "collect_sources", lambda *a, **kw: ([page], []))
    monkeypatch.setattr(cli, "extract_with_programme_evidence", lambda *_: [row] if known else [])
    hits = [SearchResult(TITLE, MIRROR, "Application deadline", "summer school", "brave")]
    monkeypatch.setattr(cli, "run_discovery_queries", lambda _: (hits, []))
    monkeypatch.setattr(cli, "fetch_discovery_page", lambda src: search(DIRECT, src.url))
    calls, semantic = [], []
    extract = cli.extract_candidate
    complete = cli.complete_editions

    def observe(doc, profile, **kwargs):
        calls.append(doc.source.url)
        return extract(doc, profile, **kwargs)

    def observe_pages(pages, *args, **kwargs):
        semantic.extend(pages)
        return complete(pages, *args, **kwargs)

    monkeypatch.setattr(cli, "extract_candidate", observe)
    monkeypatch.setattr(cli, "complete_editions", observe_pages)
    with evaluation_date(DAY):
        cli.run_scan(config, tmp_path / "data", tmp_path / "reports", tmp_path / "site",
                     include_discovery=True, generate_site=False, update_readme_latest=False)
    report = json.loads((tmp_path / f"reports/{DAY}.discovery.json").read_text(encoding="utf-8"))
    manifest = json.loads((tmp_path / "data/latest_scan_manifest.json").read_text(encoding="utf-8"))
    stats = manifest["ai"]["broad_discovery"]
    assert calls == ([] if known else [DIRECT])
    assert semantic == ([page] if known else [page, search()])
    assert stats["rechecks_fetched"] == stats["pages_fetched"] == 1
    assert stats["known_after_fetch"] == (2 if known else 0)
    assert stats["candidates_extracted"] == (0 if known else 1)
    assert report["outcomes"][0]["url"] == MIRROR and report["outcomes"][0]["resolved_url"] == DIRECT
    assert report["rechecks"][0]["url"] == DIRECT
    for request in [*report["outcomes"], *report["rechecks"]]:
        assert request["fetched"] and request["extracted"] is not known
        assert (request["outcome"] == "known_source_page") is known
    assert report["provider_contribution"]["editions"] == {}
