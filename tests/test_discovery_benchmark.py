from datetime import date
import json
from pathlib import Path

import pytest

from research_school_radar.discovery_benchmark import evaluate, public_sample, score_capture


def test_rank_is_by_edition_not_raw_pages_and_preserves_query_ids():
    event = "https://www.uni.edu/school?id=27"
    alt = "https://uni.edu/apply/"
    dates = dict(start="2027-06-01", end="2027-06-05", deadline="2027-03-01")
    gold = {"as_of": "2026-12-23", "programmes": [
        dict(id="one", url=event, aliases=[alt], **dates),
        dict(id="two", url="https://uni.edu/school?id=28", aliases=[], **dates),
        dict(id="three", url="https://lab.edu/2027", aliases=[], **dates),
    ]}
    found = event + "&utm_source=feed#here"
    capture = {"generated": "2026-12-23", "results": [{"url": found}, {"url": alt}, {"url": alt}],
               "accepted_urls": [found, alt], "outcomes": [
                   {"url": found, "fetched": True, "extracted": True, "audited": True,
                    "outcome": "published", "start_date": dates["start"], "end_date": dates["end"],
                    "deadline": dates["deadline"]},
                   {"url": alt, "outcome": "known_source_page"},
                   {"url": "https://lab.edu/2027", "linked_from": found, "fetched": True,
                    "outcome": "published", "start_date": "2026-06-01"},
               ]}
    result = evaluate(gold, capture)
    assert result["hits"] == {"search": 1, "accepted": 1, "fetched": 2, "extracted": 1, "audited": 1, "published": 1}
    assert result["recall"]["published"] == 0.3333
    assert result["misses"]["published"] == ["three", "two"]
    assert result["edition_mismatch"] == ["three"]
    assert result["recall"]["fetched"] == 0.6667
    del capture["outcomes"]
    assert evaluate(gold, capture)["hits"]["audited"] is None
    gold["programmes"][1]["aliases"].append(alt)
    with pytest.raises(ValueError):
        evaluate(gold, capture)


def test_missing_search_is_not_reported_as_zero_and_gold_is_complete():
    gold = json.loads(Path("benchmarks/discovery-2026-12.json").read_text(encoding="utf-8"))
    assert len(gold["programmes"]) == 12
    assert all(p["evidence"] and p["title"] for p in gold["programmes"])
    assert evaluate(gold, {"results": [], "accepted_urls": []})["recall"]["search"] is None
    r = evaluate(gold, {"results": [{"url": "https://unrelated.edu/a"}], "accepted_urls": []})
    assert r["recall"]["search"] == 0
    assert r["recall"]["published"] is None


def _score(scan_date, *, reference=None, **overrides):
    capture = {"generated": scan_date, "query_round": 1,
               "results": [{"url": "https://example.edu/conference"}],
               "accepted_urls": [], "outcomes": [], **overrides}
    return score_capture(capture, scan_date=scan_date, reference=reference,
                         discovery={"results": len(capture["results"]), "query_round": 1})


def test_sample_window_is_inclusive_and_an_unrelated_result_is_a_real_miss():
    result = _score("2027-01-03")
    assert result["status"] == "ok"
    assert result["recall"]["search"] == 0
    assert result["valid_until"] == "2027-01-03"
    for scan_date, status in (("2026-12-22", "not_yet_valid"), ("2027-02-02", "expired")):
        excluded = _score(scan_date)
        assert excluded["status"] == status
        assert "hits" not in excluded and "recall" not in excluded
    assert excluded["sample_size"] == 0
    assert excluded["excluded_expired"] == excluded["reference_size"] == 12


@pytest.mark.parametrize("day,active,deadline", [
    ("2026-12-23", 12, "2027-01-03"),
    ("2027-01-03", 12, "2027-01-03"),
    ("2027-01-04", 10, "2027-01-10"),
    ("2027-01-11", 9, "2027-01-11"),
    ("2027-01-12", 8, "2027-01-15"),
    ("2027-02-01", 3, "2027-02-01"),
])
def test_live_denominator_only_excludes_closed_calls(day, active, deadline):
    score = _score(day)
    assert score["status"] == "ok" and score["sample_size"] == active
    assert score["reference_size"] == 12 and score["excluded_expired"] == 12 - active
    assert score["valid_until"] == deadline
    assert all(len(missed) == active for missed in score["misses"].values())
    assert "selected" not in score["recall"]  # Older reports did not record the fetch queue.
    assert all(value == 0 for value in score["recall"].values())
    public = public_sample(score)
    assert public["sample_size"] == active and public["excluded_expired"] == 12 - active
    assert public["reference_size"] == 12
    assert not set(public) & {"misses", "matches", "edition_mismatch", "expired_ids"}


def test_independent_holdout_measures_fetch_budget_separately_from_search_and_fetch():
    from research_school_radar.discovery_benchmark import HOLDOUT
    gold = json.loads(Path("benchmarks/discovery-2026-12.json").read_text(encoding="utf-8"))
    holdout = json.loads(HOLDOUT.read_text(encoding="utf-8"))

    def urls(sample):
        return {url for item in sample["programmes"] for url in [item["url"], *item.get("aliases", [])]}

    assert not urls(gold) & urls(holdout)
    assert all(item["evidence"] and item["title"] for item in holdout["programmes"])
    first, second = holdout["programmes"][:2]
    selected = [first["url"]]
    accepted = [*selected, second["url"]]
    score = _score("2026-12-24", reference=HOLDOUT, results=[{"url": url} for url in accepted],
                   accepted_urls=accepted, selected_urls=selected)
    assert score["sample_size"] == 8
    assert score["hits"]["search"] == score["hits"]["accepted"] == 2
    assert score["matches"]["selected"] == [first["id"]]
    assert not score["hits"]["fetched"]
    assert _score("2027-01-05", reference=HOLDOUT)["sample_size"] < 8


def test_regional_references_are_disjoint_and_expire_independently():
    from research_school_radar.discovery_benchmark import REFERENCE_SETS, REGIONAL, _index

    ids, urls = set(), set()
    for _, path in REFERENCE_SETS.values():
        sample = json.loads(path.read_text(encoding="utf-8"))
        editions, aliases = _index(sample)
        assert not ids.intersection(editions) and not urls.intersection(aliases)
        ids.update(editions)
        urls.update(aliases)
    assert len(ids) == 87
    for cohort, count in (("discovery_winter", 8), ("discovery_asia", 3), ("discovery_americas", 14),
                          ("discovery_europe", 14), ("discovery_international", 11)):
        reference = REFERENCE_SETS[cohort][1]
        assert _score("2026-12-25", reference=reference)["status"] == "not_yet_valid"
        assert _score("2026-12-26", reference=reference)["sample_size"] == count
    assert _score("2026-12-25", reference=REFERENCE_SETS["discovery_linked"][1])["sample_size"] == 8
    assert _score("2026-12-24", reference=REGIONAL)["sample_size"] == 6
    assert _score("2027-01-08", reference=REGIONAL)["sample_size"] == 4


def test_blind_sample_never_retroactively_changes_the_five_observed_rounds():
    from research_school_radar.discovery_benchmark import REFERENCE_SETS, active_references, evaluate_rotation

    reference = REFERENCE_SETS["discovery_blind"][1]
    gold = json.loads(reference.read_text(encoding="utf-8"))
    assert gold["as_of"] == "2026-12-30" and gold["evaluation_from"] == "2026-12-31"
    assert all(row["title"] and row["evidence"] for row in gold["programmes"])
    total = 0
    for day in (25, 26, 27, 29, 30):
        samples, active, _ = active_references(REFERENCE_SETS, date(2026, 12, day))
        total += len(active)
        assert samples["discovery_blind"] == (set(), "not_yet_valid")
    assert total == 370
    old = public_sample(_score(gold["as_of"], reference=reference))
    assert old["status"] == "not_yet_valid" and old["sample_size"] == 0
    assert old["as_of"] == gold["as_of"] and old["evaluation_from"] == gold["evaluation_from"]
    capture = {"query_round": 1, "generated": gold["as_of"], "results": [{"url": gold["programmes"][0]["url"]}]}
    with pytest.raises(ValueError, match="predates"):
        evaluate(gold, capture)
    with pytest.raises(ValueError, match="window"):
        evaluate_rotation(gold, [capture])
    capture["generated"] = gold["evaluation_from"]
    assert evaluate(gold, capture)["hits"]["search"] == 1
    assert evaluate_rotation(gold, [capture])["hits"]["search"] == 1
    assert _score(capture["generated"], reference=reference)["sample_size"] == 3
    assert len(active_references(REFERENCE_SETS, date(2026, 12, 31))[1]) == 87
    with pytest.raises(ValueError, match="before reference checks"):
        evaluate(dict(gold, evaluation_from="2026-12-29"), capture)


def _outcome(school, **changes):
    return {"url": school["url"], "fetched": True, "extracted": True, "audited": True,
            "outcome": "published", "start_date": school["start"], "end_date": school["end"],
            "deadline": school["deadline"], **changes}


def test_live_stages_exclude_expired_aliases_but_offline_replay_keeps_historical_sample():
    gold = json.loads(Path("benchmarks/discovery-2026-12.json").read_text(encoding="utf-8"))
    closed, current = gold["programmes"][0], gold["programmes"][3]
    rows = [_outcome(s, url=url) for s in (closed, current) for url in [s["url"], *s["aliases"]]]
    data = {"results": [{"url": r["url"]} for r in rows], "accepted_urls": [r["url"] for r in rows],
            "outcomes": rows}
    live = _score("2027-01-04", **data)
    assert all(ids == [current["id"]] for ids in live["matches"].values())
    assert all(ratio == 0.1 for ratio in live["recall"].values())
    assert all(closed["id"] not in ids for ids in live["misses"].values())
    offline = evaluate(gold, {**data, "generated": "2027-01-04"})
    assert offline["sample_size"] == 12
    assert all(count == 2 for count in offline["hits"].values())


def test_live_reused_url_requires_current_edition_at_each_record_stage():
    gold = json.loads(Path("benchmarks/discovery-2026-12.json").read_text(encoding="utf-8"))
    school = gold["programmes"][3]
    url = school["url"]
    stale = _score("2027-01-04", results=[{"url": url, "title": "Vienna BioCenter Summer School 2026"}],
                   accepted_urls=[url], outcomes=[_outcome(school, start_date="2026-07-01")])
    assert not any(stale["hits"].values())
    assert stale["edition_mismatch"] == [school["id"]]
    for field in ("start_date", "end_date", "deadline"):
        incomplete = _score("2027-01-04", results=[{"url": url}], accepted_urls=[url],
                            outcomes=[_outcome(school, **{field: None})])
        assert incomplete["hits"] == {"search": 1, "accepted": 1, "fetched": 1,
                                      "extracted": 0, "audited": 0, "published": 0}
    rejected = _score("2027-01-04", results=[{"url": url}], accepted_urls=[url],
                      outcomes=[_outcome(school, outcome="audit_rejected")])
    assert rejected["hits"]["audited"] == 1 and rejected["hits"]["published"] == 0


def test_official_document_matching_accepts_opaque_routes_but_not_nearby_pages(tmp_path):
    host = "https://www.example.edu/"
    school = dict(id="imaging", url=host + "?content/2964", start="2027-06-01", end="2027-06-05",
                  deadline="2027-03-01")
    other = dict(school, id="computing", url=host + "?content/3046")
    gold = {"as_of": "2026-12-23", "programmes": [school, other]}
    reference = tmp_path / "sample.json"
    reference.write_text(json.dumps(gold), encoding="utf-8")
    first = school["url"] + "&utm_source=listing"
    urls = [first, host, host + "?content/29640", host + "other?content/3046",
            host + "?content/3046&track=2", "https://www.example.edu.invalid/?content/3046"]
    capture = {"results": [{"url": url} for url in urls], "accepted_urls": urls,
               "outcomes": [_outcome(school, url=url) for url in urls]}
    for result in (evaluate(gold, capture), _score("2027-01-04", reference=reference, **capture)):
        assert all(ids == ["imaging"] for ids in result["matches"].values())
    for invalid in (host, host + "?utm_medium=test"):
        with pytest.raises(ValueError):
            evaluate(dict(gold, programmes=[dict(school, url=invalid)]), capture)


def test_expired_anchor_cannot_be_reassigned_to_active_page_or_unrelated_redirect(tmp_path):
    active = dict(id="open", url="https://example.edu/school", deadline="2027-01-20",
                  start="2027-06-01", end="2027-06-05")
    expired = dict(active, id="closed", deadline="2027-01-01", url=active["url"] + "#early-track")
    reference = tmp_path / "gold.json"
    reference.write_text(json.dumps({"as_of": "2026-12-23", "programmes": [active, expired]}), encoding="utf-8")
    partner = "https://partner.edu/announcement"
    score = _score("2027-01-04", reference=reference, results=[{"url": expired["url"]}, {"url": partner}],
                   accepted_urls=[expired["url"], partner],
                   outcomes=[_outcome(expired), _outcome(active, url=partner, resolved_url=active["url"])])
    assert score["sample_size"] == 1 and score["edition_mismatch"] == []
    assert score["hits"] == {"search": 0, "accepted": 0, "fetched": 1, "extracted": 1, "audited": 1, "published": 1}


def test_absent_requests_and_unusable_results_are_unmeasured():
    day = "2027-01-04"
    for changes in ({"queries": []}, {"results": [{}]}, {"results": [{"url": "not a URL"}]}):
        score = _score(day, **changes)
        assert score["status"] != "ok" and "hits" not in score and "recall" not in score
    data = {"generated": day, "query_round": 1, "results": [{"url": "https://example.edu/page"}],
            "accepted_urls": [], "outcomes": []}
    score = score_capture(data, scan_date=day, discovery={"queries": 0, "results": 1, "query_round": 1})
    assert score["status"] == "no_queries" and "recall" not in score


def test_sample_absence_interrupted_capture_and_no_provider_cannot_score_zero(tmp_path):
    missing = tmp_path / "missing.json"
    invalid = tmp_path / "bad.json"
    invalid.write_text('{"programmes": [{}]}', encoding="utf-8")
    day = "2026-12-23"
    assert _score(day, reference=missing)["status"] == "missing_reference"
    assert _score(day, reference=invalid)["status"] == "invalid_reference"
    assert _score(day, query_round=2)["status"] == "capture_mismatch"
    assert _score(day, outcomes=None)["status"] == "incomplete_capture"
    assert _score(day, results=[])["status"] == "no_search_results"
    assert "recall" not in _score(day, results=[])
