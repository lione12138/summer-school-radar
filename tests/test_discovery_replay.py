import json

import pytest

from research_school_radar.discovery_history import _document, _title
from research_school_radar.discovery_replay import main, replay

NEWS = "https://news.edu/news"
CALL = "https://lab.edu/school"
KNOWN = "https://old.edu/school"
OTHER = "https://other.edu/school"


def references(tmp_path, *urls, start="2026-12-26", end="2026-12-30"):
    path = tmp_path / "gold.json"
    rows = [{"id": f"edition-{i}", "url": url, "deadline": end, "start": "2027-05-01", "end": "2027-05-08"}
            for i, url in enumerate(urls)]
    path.write_text(json.dumps({"as_of": start, "programmes": rows}), encoding="utf-8")
    return {"sample": ("Sample", path)}


def capture(day="2026-12-26"):
    return {
        "generated": day, "query_round": 4,
        "results": [
            {"url": NEWS, "title": "News", "query": "private query", "retained": True},
            {"url": KNOWN, "title": "2027 Physics Winter School", "query": "first", "retained": True},
            {"url": CALL, "title": "FAQ", "query": "first", "retained": False},
            {"url": CALL, "title": "Climate Summer School 2027", "query": "second", "retained": True},
        ],
        "accepted_urls": [NEWS, KNOWN, CALL], "selected_urls": [NEWS],
        "outcomes": [{"url": NEWS, "outcome": "no_extraction"},
                     {"url": KNOWN, "outcome": "known_source_page"},
                     {"url": CALL, "outcome": "page_budget"}],
        "matched_rechecks": [], "recent_misses": {},
        "rechecks": [{"url": OTHER, "outcome": "published"}],
    }


def test_selection_uses_retained_result_and_only_open_edition_days(tmp_path):
    refs = references(tmp_path, CALL, KNOWN, OTHER)
    report = replay([capture(day) for day in ("2026-12-31", "2026-12-30", "2026-12-26", "2026-12-25")],
                    references=refs)
    totals = report["totals"]
    assert totals["editions"] == dict(open=6, search=4, accepted=4, eligible=2, captured=0, replayed=2)
    assert totals["unique_replayed"] == 1
    assert totals["pages"] == dict(search_slots=4, separate_rechecks=4, replaced=4, direct_published=0,
                                   direct_published_retained=0, published_leads=0, published_leads_retained=0)
    assert totals["misses"] == dict(no_search_match=2, filtered=0, known_source_page=2,
                                    outside_queue=0, page_budget=0)
    assert totals["replaced_outcomes"] == {"no_extraction": 4}
    assert not totals["regression"]
    assert [r["gained"] for r in report["rounds"]] == [[], ["edition-0"], ["edition-0"], []]
    row = report["rounds"][1]
    assert row["misses"] == dict(no_search_match=1, filtered=[], known_source_page=["edition-1"],
                                 outside_queue=[], page_budget=[])
    assert row["samples"]["sample"] == row["editions"]
    assert "private query" not in json.dumps(report)
    assert NEWS not in json.dumps(report)


def test_unique_gaps_exclude_published_and_ambiguous_editions(tmp_path):
    refs = references(tmp_path, CALL, OTHER, "https://absent.edu/call", "https://ambiguous.edu/call")
    current = {"edition_id": "one", "source_url": OTHER, "application_status": "open",
               "start_date": "2027-05-01", "end_date": "2027-05-08", "application_deadline": "2026-12-30"}
    ambiguous = dict(current, source_url="https://ambiguous.edu/call", edition_id="two")
    site = {"generated": "2026-12-27", "opportunities": [current, ambiguous, dict(ambiguous, edition_id="three")]}
    days = [capture("2026-12-27"), capture("2026-12-26")]
    report = replay(days, references=refs, directory=site)
    assert report["totals"]["unique_active"] == 4 and report["totals"]["unique_search"] == 1
    assert report["totals"]["misses"]["no_search_match"] == 6
    gaps = report["directory"]
    assert gaps["listed"] == 1 and gaps["ambiguous"] == ["edition-3"]
    assert gaps["unlisted_with_search_hit"] == ["edition-0"]
    assert gaps["unlisted_without_search_hit"] == ["edition-2"]
    assert gaps["listed_without_search_hit"] == ["edition-1"]
    assert OTHER not in json.dumps(report)
    with pytest.raises(ValueError, match="final capture"):
        replay(days, references=refs, directory=dict(site, generated="2026-12-28"))


def test_matched_recheck_occupies_an_existing_search_slot(tmp_path):
    data = capture()
    data["matched_rechecks"] = [NEWS]
    data["outcomes"][0]["outcome"] = "published"
    row = replay([data], references=references(tmp_path, CALL))["rounds"][0]
    assert row["misses"]["page_budget"] == ["edition-0"]
    assert row["pages"]["replaced"] == 0
    assert row["pages"]["direct_published_retained"] == 1


def test_regression_detects_loss_even_if_other_sample_gained(tmp_path):
    report = replay([capture()], references=references(tmp_path, NEWS, CALL))
    assert report["rounds"][0]["lost"] == ["edition-0"]
    assert report["rounds"][0]["gained"] == ["edition-1"]
    assert report["totals"]["regression"]


def test_redirected_lead_is_protected_even_when_a_linked_target_would_enter_directly(tmp_path):
    data = capture()
    data["outcomes"][0]["resolved_url"] = OTHER
    data["outcomes"][2].update(outcome="published", linked_from=OTHER)
    totals = replay([data], references=references(tmp_path, CALL))["totals"]
    assert totals["editions"]["replayed"] == 1
    assert totals["pages"]["direct_published"] == 0
    assert totals["pages"]["published_leads"] == 1
    assert totals["pages"]["published_leads_retained"] == 0
    assert totals["regression"]


def test_cli_guards_direct_publications_outside_reference_sets(tmp_path, capsys):
    data = capture()
    data["outcomes"][0]["outcome"] = "published"
    path = tmp_path / "private.discovery.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert main([str(path), "--fail-on-loss"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["totals"]["pages"]["direct_published_retained"] == 0
    assert report["totals"]["pages"]["direct_published"] == 1
    assert main([str(path)]) == 0


def test_replay_respects_history_and_date_bounded_protection(tmp_path):
    data = capture()
    title = "Physics Winter School 2027"
    data["results"][0]["title"] = title
    data["recent_misses"] = {_document(NEWS): {"title": _title(title)}}
    windows = [{"start": "2026-12-26", "end": "2026-12-26", "urls": [NEWS]}]
    result = replay([data, {**data, "generated": "2026-12-27"}], references=references(tmp_path, CALL),
                    windows=windows)
    assert [r["editions"]["replayed"] for r in result["rounds"]] == [0, 1]


def test_old_capture_marks_missing_inputs_and_checks_title_year(tmp_path):
    data = capture()
    del data["matched_rechecks"], data["recent_misses"]
    data["results"].pop(2)
    data["results"][-1]["title"] = "Climate Summer School 2026"
    for row in data["results"]:
        del row["retained"]
    result = replay([data], references=references(tmp_path, CALL))
    assert result["totals"]["rounds_with_missing_inputs"] == 1
    assert result["rounds"][0]["missing_inputs"] == ["matched_rechecks", "recent_misses", "retained"]
    assert result["totals"]["editions"]["search"] == 0


def test_missing_or_inconsistent_snapshots_are_not_scored():
    data = capture()
    with pytest.raises(ValueError, match="distinct date"):
        replay([data, data])
    with pytest.raises(ValueError, match="selected_urls"):
        replay([{**data, "selected_urls": None}])
    with pytest.raises(ValueError, match="Inconsistent"):
        replay([{**data, "matched_rechecks": [CALL]}])
    with pytest.raises(ValueError, match="Unobserved"):
        replay([{**data, "results": []}])
    with pytest.raises(ValueError, match="Missing retained"):
        replay([{**data, "results": data["results"][:-1]}])
