from datetime import date
from pathlib import Path

import pytest
import responses

from research_school_radar import search
from research_school_radar.discovery_benchmark import evaluate, evaluate_rotation
from research_school_radar.discovery_filter import filter_discovery_results
from research_school_radar.empty_source_recovery import grouped_query_plan
from research_school_radar.query_metrics import capture_results, query_metrics
from research_school_radar.utils import load_yaml


DAY = date(2026, 12, 25)


def test_wording_pairs_share_a_slot_and_keep_country_and_engine_balance(monkeypatch):
    config = load_yaml(Path("config/queries.yaml"))
    monkeypatch.setattr(search, "_api_key", lambda _: "test")
    groups = config["queries"]
    plans = []
    for n in range(1, 18):
        plan = grouped_query_plan(groups, today=DAY, round_number=n, limit=20)
        routes = search.primary_routes(plan, config["regional_families"], n)
        assert len(plan) == 20 and list(routes.values()).count("brave") == 10
        assert all("2027" in query and "{" not in query for query in plan)
        plans.append(routes)
    assert plans[0] == plans[16]
    for start in (0, 8):
        first = {q: owner for p in plans[start:start+4] for q, owner in p.items()}
        second = {q: owner for p in plans[start+4:start+8] for q, owner in p.items()}
        assert len(first) == 80 and first.keys() == second.keys()
        assert all(first[q] != second[q] for q in first)
        assert len({q.split()[0] for q in first if q.startswith("site:")}) == 40
    changed = [(a, b) for a, b in zip(plans[2], plans[10]) if a != b]
    assert len(changed) == 12
    for a, b in changed:
        assert plans[2][a] == plans[10][b]
        if a.startswith("site:"):
            assert b.split()[0] == a.split()[0]
    with pytest.raises(ValueError):
        grouped_query_plan({"bad": [["only one"]]}, today=DAY, round_number=1, limit=1)


def test_every_family_alternates_between_engines_without_duplicate_requests(monkeypatch):
    config = load_yaml(Path("config/queries.yaml"))
    monkeypatch.setattr(search, "_api_key", lambda _: "test")
    rounds = {}
    for n in range(1, 9):
        plan = grouped_query_plan(config["queries"], today=DAY, round_number=n, limit=20)
        routes = search.primary_routes(plan, config["regional_families"], n)
        assert list(routes) == list(plan)
        assert list(routes.values()).count("brave") == 10
        for family in config["queries"]:
            assert {routes[q] for q in plan if plan[q] == family} == {"serper", "brave"}
        for query, provider in routes.items():
            rounds.setdefault(query, []).append(provider)
    assert len(rounds) == 80
    assert all(sorted(owners) == ["brave", "serper"] for owners in rounds.values())


@responses.activate
def test_routed_batches_keep_provider_positions_and_cap_oversized_payloads(monkeypatch):
    monkeypatch.setattr(search, "_api_key", lambda _: "test")
    pauses = []
    monkeypatch.setattr(search.time, "sleep", pauses.append)
    payload = [{"title": f"Call {n}", "link": f"https://uni.edu/{n}", "url": f"https://uni.edu/{n}"}
               for n in range(15)]
    responses.add(responses.POST, search.SERPER_ENDPOINT, json={"organic": payload})
    responses.add(responses.GET, search.BRAVE_ENDPOINT, json={"web": {"results": payload}})
    routes = {"site:ac.uk school": "brave", "site:at school": "serper",
              "graduate school": "serper", "summer research": "brave"}
    rows, errors = search.run_primary_queries(routes)
    assert len(responses.calls) == 4 and not errors
    assert pauses == [search.BRAVE_REQUEST_INTERVAL_SECONDS]
    assert [(row.query, row.provider, row.position) for row in rows] == [
        (query, provider, position) for query, provider in routes.items()
        for position in range(1, 6 if query.startswith("site:") or provider == "brave" else 11)
    ]


@pytest.mark.parametrize("available", ["serper", "brave", "unavailable"])
@responses.activate
def test_one_or_no_engine_keeps_the_fallback_bounded(monkeypatch, available):
    monkeypatch.setattr(search, "_api_key", lambda name: "test" if name.lower().startswith(available) else "")
    plan = {"site:ca school": "region", "school": "calls"}
    routes = search.primary_routes(plan, ["region"], 1)
    assert set(routes.values()) == {available}
    if available == "brave":
        monkeypatch.setattr(search.time, "sleep", lambda _: None)
        responses.add(responses.GET, search.BRAVE_ENDPOINT, json={"web": {"results": []}})
    if available == "serper":
        responses.add(responses.POST, search.SERPER_ENDPOINT, json={"organic": []})
    hits, errors = search.run_primary_queries(routes)
    assert hits == []
    assert len(responses.calls) == (0 if available == "unavailable" else 2)
    assert bool(errors) == (available != "serper")


@responses.activate
def test_engine_failure_cannot_consume_another_query_slot(monkeypatch):
    monkeypatch.setattr(search, "_api_key", lambda _: "test")
    responses.add(responses.POST, search.SERPER_ENDPOINT, status=429)
    responses.add(responses.GET, search.BRAVE_ENDPOINT, json={"web": {"results": [
        {"title": "Alpine Summer School 2027", "url": "https://lab.edu/school"}
    ]}})
    hits, errors = search.run_primary_queries({"site:ca training": "brave", "alpine": "serper"})
    assert len(responses.calls) == 2 and len(errors) == 1
    assert [hit.query for hit in hits] == ["site:ca training"]


def test_named_current_result_supersedes_an_earlier_faq_and_receives_credit_once():
    url = "https://uni.edu/summer-school"
    faq = search.SearchResult("Summer School FAQs 2026", url, "", "a", "serper")
    call = search.SearchResult("Alpine Summer School 2027", url + "/?utm_source=search", "", "b", "brave")
    duplicate = search.SearchResult(call.title, url, "", "c", "serper")
    rows = [faq, call, duplicate]
    filtered = filter_discovery_results(rows, today=DAY)
    assert filtered.accepted == [call] and filtered.rejected == {"duplicate_url": 2}
    capture = capture_results(rows, filtered.accepted, {}, {}, DAY.year)
    assert [row["retained"] for row in capture["results"]] == [False, True, False]
    assert all("snippet" not in row for row in capture["results"])
    capture.update(queries=["a", "b", "c"], accepted_urls=[call.url], selected_urls=[call.url])
    counts = query_metrics(capture, capture["query_providers"])
    assert counts["brave"]["selected"] == counts["brave"]["results"] == 1
    assert counts["serper"]["results"] == counts["serper"]["empty_queries"] == 0


def test_rotation_uses_shared_window_unique_editions_and_distinguishes_unobserved_stages():
    row = dict(id="a", url="https://uni.edu/a", deadline="2027-01-03", start="2027-07-02", end="2027-07-12")
    old = dict(row, id="b", url="https://uni.edu/b", deadline="2026-12-25")
    gold = dict(as_of="2026-12-25", programmes=[row, old])
    capture = dict(generated="2026-12-25", query_round=5, results=[{"url": r["url"]} for r in (row, old)],
                   accepted_urls=[row["url"], old["url"]], outcomes=[{"url": row["url"], "fetched": True}])
    assert evaluate(gold, capture)["hits"]["published"] is None
    later = dict(capture, generated="2026-12-28", query_round=6, selected_urls=[row["url"]],
                 outcomes=[{"url": row["url"], "fetched": True, "extracted": False, "outcome": "no_extraction"}])
    combined = evaluate_rotation(gold, [later, capture])
    assert combined["sample_size"] == combined["excluded_expired"] == 1
    assert combined["hits"] == dict(search=1, accepted=1, selected=None, fetched=1,
                                    extracted=None, audited=None, published=None)
    assert combined["per_scan"][1]["extracted"] == 0
    for invalid in (capture, dict(later, query_round=7), dict(later, results=[]), dict(later, generated="2027-03-01")):
        with pytest.raises(ValueError):
            evaluate_rotation(gold, [capture, invalid])
