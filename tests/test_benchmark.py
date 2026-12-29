import json
from pathlib import Path

from research_school_radar.benchmark import evaluate, evaluate_discovery
from research_school_radar.utils import load_yaml


def test_fixed_date_gold_benchmark_does_not_regress():
    current = evaluate(Path("benchmarks/gold.json"), load_yaml(Path("config/profile.yaml")))
    baseline = json.loads(Path("benchmarks/baseline.json").read_text(encoding="utf-8"))
    assert current["cases"] >= 30
    assert current['field_errors'] == 0, [r for r in current['results'] if r['field_errors']]
    assert current["false_positives"] <= baseline["false_positives"]
    assert current["found"] >= baseline["found"]
    assert current["correctly_published"] >= baseline["correctly_published"]
    assert len(current["extraction_misses"]) == current["known_pages"] - current["found"]
    assert current["publication_misses"] == current["misses"]
    results = {item["id"]: item for item in current["results"]}
    for case_id, daily_price in (("official-003", 0), ("official-055", 235.2), ("official-058", 234)):
        case = results[case_id]
        assert case["found"] and not case["published"]
        assert case["deadline"] == "2026-09-27" and "27 September 2026" in case["deadline_evidence"]
        assert case_id in current["deadline_label_conflicts"] and case_id not in current["extraction_misses"]
        assert "application deadline has passed" in case["failed_hard_conditions"]
        captured = case["capture_day"]
        assert captured["as_of"] == "2026-09-23" and not captured["failed_hard_conditions"]
        assert captured["fee_eur_per_day"] == daily_price
        assert captured["tier"] == ("low-fee" if not daily_price else "")
        assert captured["over_daily_limit"] == bool(daily_price)
    assert "capture_day" not in results["boundary-free"]
    prior = {item["id"]: item for item in baseline["results"]}
    for item in current["results"]:
        old = prior[item["id"]]
        if old["found"] and old["expected_found"]:
            assert item["found"], item["id"]
        if old["published"] and old["expected_publish"]:
            assert item["published"], item["id"]


def test_benchmark_distinguishes_missing_page_extraction_from_expired_call(tmp_path):
    fixtures = Path("benchmarks/pages")
    cases = []
    for case_id in ("boundary-free", "boundary-degree"):
        html = f"{case_id}.html"
        (tmp_path / html).write_bytes((fixtures / html).read_bytes())
        cases.append(dict(id=case_id, html=html, kind="official_capture", expected_found=True,
                          expected_publish=True, title=case_id, source_layer="1", url=f"https://example.edu/{case_id}"))
    path = tmp_path / "gold.json"
    profile = load_yaml(Path("config/profile.yaml"))
    for day in ("2026-11-01", "2026-11-02"):
        path.write_text(json.dumps(dict(as_of=day, cases=cases)), encoding="utf-8")
        result = evaluate(path, profile)
        assert result["extraction_misses"] == ["boundary-degree"]
        assert result["results"][1]["extraction_blockers"]
        assert result["deadline_label_conflicts"] == ([] if day == "2026-11-01" else ["boundary-free"])
        assert result["publication_misses"] == result["deadline_label_conflicts"] + ["boundary-degree"]
        assert "capture_day" not in result["results"][0]


def test_discovery_coverage_distinguishes_search_and_prefilter_losses(tmp_path):
    gold = tmp_path / "gold.json"
    captured = tmp_path / "capture.json"
    gold.write_text(json.dumps({"as_of": "2026-09-28", "cases": [
        {"kind": "official_capture", "expected_publish": True, "url": f"https://example.edu/{name}"}
        for name in ("a", "b", "c")]}))
    captured.write_text(json.dumps({"results": [{"url": "https://example.edu/a"}, {"url": "https://example.edu/b"}],
                                    "accepted_urls": ["https://example.edu/a"]}))
    result = evaluate_discovery(gold, captured)
    assert result["known_eligible_urls"] == 3
    assert result["search_found"] == 2 and result["prefilter_retained"] == 1
    assert result["missing_urls"] == ["https://example.edu/c"]
