from datetime import date, timedelta
import json
from pathlib import Path

from research_school_radar import cli
from research_school_radar.empty_source_recovery import (
    budgeted_pages, discovery_queue, discovery_round, grouped_queries, recovery_queries,
)
from research_school_radar.models import Page, Source
from research_school_radar.run_date import evaluation_date
from research_school_radar.search import SearchResult
from research_school_radar.utils import load_yaml


def test_january_scheduled_scans_rotate_groups_and_empty_hosts():
    groups = load_yaml(Path("config/queries.yaml"))["queries"]
    sources = [Source(str(n), f"https://school-{n}.edu/", "1", "Europe", "university") for n in range(84)]
    sources.append(Source("mirror", "https://www.school-0.edu/news", "1", "Europe", "university"))
    state = {"mode": "full", "source_health": [
        {"name": s.name, "consecutive_empty_scans": 5} for s in sources
    ]}
    visited, queries = set(), set()
    assert all("2027" in q for _, q in recovery_queries(sources, state, today=date(2026, 12, 31)))
    for offset in range(49):
        day = date(2027, 1, 1) + timedelta(days=offset)
        if day.weekday() not in (0, 2, 4):
            continue
        refresh = {"mode": "status-refresh", "source_scan": state}
        n = discovery_round(refresh)
        recovery = recovery_queries(sources, refresh, today=day)
        assert len(recovery) == 4
        assert all("2027" in q and "2028" not in q for _, q in recovery)
        visited.update(source.name for source, _ in recovery)
        assert len(visited) == n * 4
        plan = grouped_queries(groups, today=day, round_number=n, limit=20)
        assert len(set(plan)) == 20
        assert all(any(q.startswith(f"site:{domain} ") for q in plan)
                   for domain in ("study.eu", "summerschoolsineurope.eu"))
        queries.update(plan)
        if n == 2:
            assert len(queries) == sum(map(len, groups.values()))
        if n == 13:
            assert day == date(2027, 1, 29) and len(visited) == 52
        state["ai"] = {"broad_discovery": {"query_round": n}}
    assert len(visited) == 84


def test_small_budgets_rotate_even_when_families_outnumber_slots():
    groups = {"a": ["first", "last"], "b": ["second"]}
    assert [grouped_queries(groups, today=date(2027, 1, 1), round_number=n, limit=1)
            for n in (1, 2, 3)] == [["first"], ["second"], ["last"]]


def test_page_budget_includes_top_hits_from_late_recovery_and_resolution_queries():
    hits = [SearchResult("University summer school", f"https://school.edu/{q}/{i}", "", str(q))
            for q in range(32) for i in range(5)]
    selected = budgeted_pages(hits)
    assert len(selected) == 40
    assert selected[:32] == hits[::5]


def test_titles_and_unseen_hosts_compete_across_queries_before_auxiliary_pages():
    def hit(title, address, query):
        return SearchResult(title, "https://" + address, "Summer school 2027", query)

    generic = hit("University news", "news.edu/events", "news")
    campus = hit("Climate Summer School 2027", "alpha.edu/climate", "climate")
    duplicate_host = hit("Summer School 2027", "www.alpha.edu/programme", "climate")
    faq = hit("Application FAQs", "lab.ac.at/summer-school/faq", "resolution")
    partner = hit("Summer School 2027 Open Positions", "ally.edu/post", "resolution")
    main = hit("Summer School", "lab.ac.at/summer-school/", "resolution")
    hits = [generic, campus, duplicate_host, faq, partner, main]
    day = date(2026, 12, 24)
    assert budgeted_pages(hits, today=day, limit=3) == [campus, partner, main]
    assert budgeted_pages(hits, today=day, limit=0) == []
    assert budgeted_pages(hits, today=day) == [campus, partner, main, generic, duplicate_host, faq]


def test_rechecks_reuse_only_open_verified_urls_and_share_the_search_budget():
    from research_school_radar.candidate_io import candidate_to_dict
    from research_school_radar.extract import sample_candidate
    from research_school_radar.filter import apply_hard_filters
    from research_school_radar.programme_catalog import edition_identity

    today = date(2026, 12, 24)
    profile = load_yaml(Path("config/profile.yaml"))
    with evaluation_date(today):
        item = apply_hard_filters(sample_candidate(profile), profile)
        item.source_layer = "discovery"
        item.discovery_verified = True
        base = candidate_to_dict(item)
        rows = [dict(base, source_url=f"https://uni.edu/{i}", identity_key=str(i)) for i in range(10)]
        rows[0]["discovery_verified"] = False
        rows[1]["deadline"] = "2026-12-23"
        rows[2]["source_layer"] = "1"
        item.identity_key = "3"
        snapshot = {"opportunities": rows, "withdrawn_editions": [{"id": edition_identity(item)}]}
        results = [SearchResult("Summer School", f"https://example.edu/{i}", "", "test") for i in range(42)]
        results.append(SearchResult("Summer School", "https://uni.edu/5", "", "test", "brave"))
        selected, rechecks = discovery_queue(results, {"https://uni.edu/4"}, snapshot, today=today)
        assert len(selected) + len(rechecks) == 40
        assert selected[0] == results[-1]
        assert [r.url for r in rechecks] == [f"https://uni.edu/{i}" for i in (6, 7, 8)]
        assert all(not r.title and not r.snippet and r.provider == "recheck" for r in rechecks)
        assert discovery_queue(results, set(), {}, today=today)[1] == []


def test_budget_prefers_current_calls_to_auxiliary_and_previous_edition_pages():
    def hit(title, slug, query):
        return SearchResult(title, f"https://school.edu/{slug}", "", query)

    faq = hit("FAQ | Marine Summer School 2027", "faq", "a")
    past = hit("Marine Summer School 2026", "archive", "a")
    first = hit("Marine Summer School", "marine", "a")
    grants = hit("Grants | Summer School 2027", "travel-grants", "b")
    call = hit("Applications open for Climate Summer School 2027", "summer-school-2026", "b")
    second = hit("Ecology Summer School 2027", "eco", "a")
    hits = [faq, past, first, grants, call, second]
    today = date(2026, 12, 23)
    assert budgeted_pages(hits, today=today, limit=3) == [second, call, first]
    assert len(budgeted_pages(hits, today=today)) == len(hits)
    assert budgeted_pages([past, first], today=date(2026, 2, 1), limit=1) == [past]


def test_private_discovery_report_distinguishes_misses_from_rejections(monkeypatch, tmp_path):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "profile.yaml").write_text("{}", encoding="utf-8")
    (config_dir / "queries.yaml").write_text("queries: {quality: [test]}", encoding="utf-8")
    url = "https://school.edu/events"
    source = Source("School", url, "1", "Europe", "university")
    monkeypatch.setattr(cli, "_load_sources", lambda *_: [source])
    monkeypatch.setattr(cli, "collect_sources", lambda *_a, **_k: ([Page(url, "", "", "", source, date.today())], []))
    hits = [SearchResult("University summer school", url + suffix, "Application", "test")
            for suffix in ("?utm_source=search", "/unreachable", "/listing")]
    hits.append(SearchResult("Vienna BioCenter Summer School 2027", "https://training.vbc.ac.at/summer-school/",
                             "University summer school application deadline", "test"))
    monkeypatch.setattr(cli, "run_discovery_queries", lambda _: (hits, []))

    def fake_fetch(source):
        if source.url.endswith("/unreachable"):
            raise ValueError("offline fixture")
        return Page(source.url, "", "", "", source, date.today())

    monkeypatch.setattr(cli, "fetch_discovery_page", fake_fetch)
    with evaluation_date(date(2026, 12, 23)):
        from research_school_radar.candidate_io import candidate_to_dict
        from research_school_radar.extract import sample_candidate
        from research_school_radar.filter import apply_hard_filters

        profile = load_yaml(Path("config/profile.yaml"))
        previous = apply_hard_filters(sample_candidate(profile), profile)
        previous.source_layer = "discovery"
        previous.discovery_verified = True
        previous.source_url = "https://another.edu/unreachable"
        (tmp_path / "data").mkdir()
        (tmp_path / "data/latest_candidates.json").write_text(
            json.dumps({"opportunities": [candidate_to_dict(previous)]}), encoding="utf-8"
        )
        cli.run_scan(config_dir, tmp_path / "data", tmp_path / "reports", tmp_path / "site",
                     include_discovery=True, generate_site=False, update_readme_latest=False)
    report = json.loads(next((tmp_path / "reports").glob("*.discovery.json")).read_text(encoding="utf-8"))
    assert [item["outcome"] for item in report["outcomes"]] == [
        "known_source_page", "fetch_failed", "no_extraction", "no_extraction",
    ]
    sample = report["discovery_sample"]
    assert report["rechecks"][0]["outcome"] == "fetch_failed"
    assert report["rechecks"][0]["url"] == previous.source_url
    assert previous.source_url not in report["selected_urls"]
    assert sample["hits"]["published"] == 0
    assert sample["matches"]["fetched"] == ["vbc-open-2027"]
    assert sample["matches"]["selected"] == ["vbc-open-2027"]
    assert sample["matches"]["extracted"] == []
    manifest = json.loads((tmp_path / "data/latest_scan_manifest.json").read_text(encoding="utf-8"))
    public = manifest["quality"]["discovery_sample"]
    stats = manifest["ai"]["broad_discovery"]
    assert stats["rechecks_requested"] == 1 and not stats["rechecks_published"]
    assert stats["search_published"] == 0
    holdout = manifest["quality"]["discovery_holdout"]
    assert holdout["status"] == "not_yet_valid"
    assert "matches" not in holdout
    assert public["status"] == "ok"
    assert public["sample_size"] == 12
    assert public["hits"] == sample["hits"]
    assert public["recall"]["fetched"] == 0.0833
    assert public["recall"]["extracted"] == 0
    assert not {"matches", "misses", "edition_mismatch"} & public.keys()
    assert "vbc" not in json.dumps(public)
