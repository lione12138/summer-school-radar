from collections import Counter
from datetime import date
import json
from pathlib import Path

import pytest

from research_school_radar import search
from research_school_radar.empty_source_recovery import grouped_query_plan
from research_school_radar.query_metrics import variant_performance
from research_school_radar.search_usage import search_session
from research_school_radar.utils import load_yaml


CONFIG = load_yaml(Path("config/queries.yaml"))
DAY = date(2026, 12, 30)


@pytest.mark.parametrize("keys,quota,engines", [
    ({"SERPER_API_KEY"}, False, ("serper",)),
    ({"BRAVE_SEARCH_API_KEY"}, False, ("brave",)),
    ({"SERPER_API_KEY", "BRAVE_SEARCH_API_KEY"}, True, ("serper",)),
    ({"SERPER_API_KEY", "BRAVE_SEARCH_API_KEY"}, False, ("serper", "brave")),
    (set(), False, ()),
])
def test_rotations_preserve_country_and_engine_budget(monkeypatch, keys, quota, engines):
    monkeypatch.setattr(search, "_api_key", lambda key: "mock" if key in keys else "")
    with search_session(brave_quota=quota):
        assert search.primary_engines() == engines
        trials = Counter()
        batches = []
        for n in range(1, 17):
            labels = {}
            plan = grouped_query_plan(CONFIG["queries"], today=DAY, round_number=n, limit=20,
                                      single_engine=len(engines) == 1, variants=labels)
            routes = search.primary_routes(plan, CONFIG["regional_families"], n, engines=engines)
            assert set(routes.values()) == (set(engines) or {"unavailable"})
            assert len(routes) == 20 and Counter(plan.values()) == {k: 2 for k in CONFIG["queries"]}
            batches.append(set(plan))
            for q, row in labels.items():
                assert row["slot"].split(":")[0] == plan[q]
                trials[row["slot"], row["pair"], row["arm"], routes[q]] += 1
        first, second, third, fourth = [set.union(*batches[i:i+4]) for i in range(0, 16, 4)]
        for rotation in (first, second, third, fourth):
            assert len(rotation) == 80
            assert len({q.split()[0] for q in rotation if q.startswith("site:")}) == 40
        if len(engines) == 1:
            assert first == third and second == fourth
        else:
            assert first == second and third == fourth
        assert len(first | second | third | fourth) == 101
        assert len({trial[0] for trial in trials}) == 21
        assert set(trials.values()) == {1 if len(engines) == 2 else 2}


def variant(first="first {cohort}", day=DAY, arm=0, provider="serper", execution="ok", empty=False):
    labels = {}
    plan = grouped_query_plan({"lab": [[first, "second {cohort}"]]}, today=day,
                              round_number=1 + 4 * arm, limit=1, single_engine=True, variants=labels)
    query, = plan
    urls = [] if empty else ["https://school.example.edu/summer/"]
    return {
        "queries": list(plan), "query_variants": labels, "query_execution": {query: execution},
        "query_providers": {query: provider},
        "results": [{"query": query, "retained": True, "url": url} for url in urls],
        "accepted_urls": urls, "selected_urls": urls,
        "outcomes": [{"url": url, "outcome": "published", "fetched": True, "extracted": True, "audited": True}
                     for url in urls],
    }


def test_comparisons_separate_engines_intakes_and_template_changes():
    calls = [variant(), variant(arm=1, execution="failed"), variant(arm=1, execution="skipped"),
             variant(arm=1, provider="brave"), variant("changed {cohort}", arm=1),
             variant(day=date(2027, 11, 1), arm=1)]
    rows = variant_performance(calls)
    assert len(rows) == 4 and not any(r["both_observed"] for r in rows)
    calls.append(variant(arm=1, day=date(2027, 1, 4), empty=True))
    matched, = [r for r in variant_performance(calls) if r["both_observed"]]
    assert matched["provider"] == "serper"
    assert matched["first"]["published"] == 1
    assert matched["second"]["queries"] == 1 and matched["second"]["results"] == 0
    assert "https:" not in json.dumps(matched) and "first 2027" not in json.dumps(matched)
    assert variant_performance([{}]) == []


def test_deduplication_keeps_owner_and_does_not_export_untrusted_labels():
    variants = {}
    plan = grouped_query_plan({"a": ["same"], "b": [["same", "alternative"]]},
                              today=DAY, round_number=1, limit=2, variants=variants)
    assert plan == {"same": "a"} and not variants
    bad = variant()
    next(iter(bad["query_variants"].values()))["slot"] = "https://example.com"
    with pytest.raises(ValueError, match="Invalid discovery variant"):
        variant_performance([bad])
