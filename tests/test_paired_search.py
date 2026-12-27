"""Comparable provider outcomes for a private one-off experiment."""
from datetime import date
import json
import sys

import pytest

from research_school_radar.paired_search import compare, main
from research_school_radar import paired_search

DAY = date(2026, 12, 26)
BASE = "https://lab.example.edu/"
QUERY = "not-for-export"
TITLE = "Field Research Summer School 2027"


def test_live_pair_is_opt_in_bounded_and_never_reads_benchmark_for_queries(monkeypatch, tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "data").mkdir()
    groups = {f"g{i}": [f"query {i} a", f"query {i} b"] for i in range(10)}
    (tmp_path / "config/queries.yaml").write_text(json.dumps({"queries": groups}))
    (tmp_path / "data/latest_scan_manifest.json").write_text("{}")
    calls = []
    def search(queries, max_results_per_query):
        assert len(queries) == 1 and max_results_per_query == 5
        calls.append(queries[0])
        return [], ["private error"] if len(calls) == 2 else []

    monkeypatch.setattr(paired_search, "sleep", lambda _: None)
    monkeypatch.setattr(paired_search, "run_refinement_queries", search)
    monkeypatch.setattr(paired_search, "run_discovery_queries", search)
    monkeypatch.setattr(paired_search, "_api_key", lambda name: "")
    with pytest.raises(ValueError):
        paired_search.collect_pair(tmp_path, DAY, 5)
    assert not calls
    monkeypatch.setattr(paired_search, "_api_key", lambda name: "stub")
    left, right = paired_search.collect_pair(tmp_path, DAY, 5)
    assert len(calls) == 24 and calls[:12] == calls[12:]
    assert calls[10:12] == ["query 8 b", "query 9 b"]
    assert right[1]["failed"] and not left[1]["failed"]
    assert "private error" not in json.dumps(right)
    folder = tmp_path / "logs/paired-search" / DAY.isoformat()
    assert json.loads((folder / "brave.json").read_text()) == right
    with pytest.raises(FileExistsError):
        paired_search.collect_pair(tmp_path, DAY, 5)
    assert len(calls) == 24


def row(owner, *pages, query=QUERY, failed=False):
    hits = [dict(query=query, title=TITLE, snippet="unpublished", url=BASE + page,
                 provider=owner, position=index)
            for index, page in enumerate(pages, 1)]
    return dict(provider=owner, query=query, count=len(hits), failed=failed, results=hits)


def test_compare_wordings_uses_matched_engines_and_counts_editions_once(refs):
    def pair(provider, old, new, failed=False):
        return dict(provider=provider, old="old", new="new", old_failed=failed, new_failed=False,
                    old_hits=row(provider, *old, query="old")["results"],
                    new_hits=row(provider, *new, query="new")["results"])

    p = pair("serper", [], ["a", "b"])
    q = pair("brave", ["c"], ["apply/a"])
    report = paired_search.compare_wordings([p, q], day=DAY, depth=1, references=refs)
    assert report["sample_size"] == 3
    assert report["total"]["pairs"] == 2
    assert report["total"]["new"] == dict(results=2, accepted=2, search_hits=1, accepted_hits=1)
    assert report["providers"]["serper"]["old"]["search_hits"] == 0
    assert not any(secret in json.dumps(report) for secret in (TITLE, BASE, "unpublished"))
    failed = pair("serper", [], ["c"], failed=True)
    report = paired_search.compare_wordings([failed], day=DAY, depth=1, references=refs)
    assert report["excluded_pairs"] == 1 and report["total"]["new"]["search_hits"] is None
    with pytest.raises(ValueError):
        paired_search.compare_wordings([p, p], day=DAY, depth=1, references=refs)
    p["new_hits"][0]["provider"] = "brave"
    with pytest.raises(ValueError):
        paired_search.compare_wordings([p], day=DAY, depth=1, references=refs)


@pytest.fixture
def refs(tmp_path):
    def sample(name, items, as_of="2026-12-20"):
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(dict(as_of=as_of, programmes=items)), encoding="utf-8")
        return name, path

    def school(slug, cutoff="2027-02-01", aliases=()):
        return dict(id="private-id-" + slug, start="2027-06-01", end="2027-06-07",
                    deadline=cutoff, url=BASE + slug, aliases=list(aliases))

    return {
        "base": sample("base", [school("a", DAY.isoformat(), [BASE + "apply/a"]), school("b")]),
        "extra": sample("extra", [school("c")]),
        "expired": sample("expired", [school("a#old", "2026-12-25")]),
        "future": sample("future", [school("d")], as_of="2026-12-27"),
    }


def test_equal_depth_across_permuted_queries_and_disjoint_samples(refs):
    serper = [row("serper", "a?utm_source=example", "apply/a", "b"),
              row("serper", "c", "d", query="two")]
    brave = [row("brave", "b", query="two"), row("brave", "apply/a", "a#old")]
    brave[0]["results"][0]["title"] = "Conference 2027"
    report = compare(serper, brave, depth=2, day=DAY, references=refs)
    assert report["paired_queries"] == 2 and report["excluded_queries"] == 0
    assert report["result_counts"] == {"serper": {"search": 4, "accepted": 4}, "brave": {"search": 3, "accepted": 2}}
    assert report["total"]["sample_size"] == 3
    assert report["total"]["search"] == {
        "serper": 2, "brave": 2, "shared": 1, "serper_only": 1, "brave_only": 1, "union": 3,
    }
    assert report["total"]["accepted"] == {
        "serper": 2, "brave": 1, "shared": 1, "serper_only": 1, "brave_only": 0, "union": 2,
    }
    assert report["samples"]["base"]["search"]["brave_only"] == 1
    assert report["samples"]["extra"]["accepted"]["serper_only"] == 1
    assert report["samples"]["expired"]["status"] == "expired"
    assert report["samples"]["future"]["status"] == "not_yet_valid"
    assert report["samples"]["future"]["search"] is None
    assert not any(secret in json.dumps(report) for secret in
                   (QUERY, BASE, "unpublished", "private-id", TITLE, "fetched", "published"))


def test_accepted_urls_measure_complementarity_outside_reference_sets(refs):
    a = row("serper", "new-1", "common/", "new-1?utm_source=duplicate")
    b = row("brave", "common?utm_source=test", "new-2", "ignored")
    b["results"][-1]["title"] = "Summer School 2023"
    report = compare([a], [b], day=DAY, depth=3, references=refs)
    assert report["accepted_url_counts"] == {
        "serper": 2, "brave": 2, "shared": 1, "serper_only": 1, "brave_only": 1, "union": 3,
    }
    assert report["total"]["accepted"]["union"] == 0
    assert "new-1" not in json.dumps(report)


def test_no_credit_from_other_years_or_an_expired_anchor_on_a_live_document(refs):
    a = row("serper", "b", "b?utm_medium=second", "a#old", "d")
    a["results"][0]["title"] = "Summer School 2026"
    a["results"][1]["title"] = "Conference 2027"
    result = compare([a], [row("brave")], day=DAY, depth=4, references=refs)
    assert result["total"]["search"]["serper"] == 1
    assert result["total"]["accepted"]["serper"] == 0
    assert result["total"]["search"]["brave"] == 0


def test_failed_and_unmatched_queries_do_not_contribute_hits_or_empty_observations(refs):
    a = [row("serper", "a"), row("serper", "b", query="unmatched")]
    b = [row("brave", failed=True), row("brave", "c", query="other")]
    missing = compare(a, b, day=DAY, depth=5, references=refs)
    assert missing["paired_queries"] == 0 and missing["excluded_queries"] == 3
    assert missing["result_counts"] is None
    assert missing["accepted_url_counts"] is None
    assert missing["total"]["status"] == "no_paired_queries"
    assert missing["total"]["search"] is missing["samples"]["base"]["accepted"] is None
    a.append(row("serper", query="empty"))
    b.append(row("brave", query="empty"))
    empty = compare(a, b, day=DAY, depth=5, references=refs)
    assert empty["paired_queries"] == 1 and empty["excluded_queries"] == 3
    assert empty["accepted_url_counts"]["union"] == 0
    assert empty["total"]["search"]["union"] == empty["total"]["accepted"]["union"] == 0


@pytest.mark.parametrize("change", [
    {"query": "other"}, {"provider": "brave"}, {"provider": "unsupported"}, {"position": 0},
    {"position": 2}, {"position": True}, {"position": 1.0}, {"url": "javascript:void(0)"}, {"snippet": None},
])
def test_reject_misattributed_or_invalid_hits(refs, change):
    a = row("serper", "a")
    a["results"][0].update(change)
    with pytest.raises(ValueError):
        compare([a], [row("brave")], day=DAY, depth=5, references=refs)


@pytest.mark.parametrize("rows", [
    [row("serper"), row("serper")], [row("brave")], [row("serper", query="  ")],
    [row("serper", "a", failed=True)], [dict(row("serper"), count=1)], [dict(row("serper"), failed=0)],
])
def test_inconsistent_captures_cannot_silently_modify_query_pairs(refs, rows):
    with pytest.raises(ValueError):
        compare(rows, [row("brave")], day=DAY, depth=5, references=refs)


def test_depth_and_reference_validation(refs):
    a, b = [row("serper", "a")], [row("brave", "a")]
    with pytest.raises(ValueError):
        compare(a, b, day=DAY, depth=0, references=refs)
    with pytest.raises(ValueError):
        compare(a, b, day=DAY, depth=5, references={**refs, "other": refs["base"]})
    report = compare(a, b, day=date(2028, 1, 1), depth=1, references=refs)
    assert report["total"]["status"] == "no_active_sample"
    assert report["total"]["search"] is None


def test_offline_cli_hides_private_data_on_success_and_failure(monkeypatch, tmp_path, capsys):
    a, b = tmp_path / "secret-a.json", tmp_path / "secret-b.json"
    a.write_text(json.dumps([row("serper", "a")]), encoding="utf-8-sig")
    b.write_text(json.dumps([row("brave")]), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["paired_search", "--serper", str(a), "--brave", str(b),
                                      "--day", DAY.isoformat(), "--depth", "5"])
    main()
    out = capsys.readouterr().out
    assert json.loads(out)["paired_queries"] == 1 and QUERY not in out and BASE not in out
    b.write_text(json.dumps([row("serper", "a")]), encoding="utf-8")
    with pytest.raises(SystemExit):
        main()
    err = capsys.readouterr().err
    assert "secret-" not in err and QUERY not in err and BASE not in err
