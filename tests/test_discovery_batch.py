"""The fetch budget is global, concurrency is across hosts, output stays in queue order."""
from datetime import date
from threading import Event, Lock

from research_school_radar import cli
from research_school_radar.discovery_outcomes import discovery_outcomes
from research_school_radar.models import Source
from research_school_radar.run_date import current_date, evaluation_date


def source(name):
    return Source(name, "https://" + name, "discovery", "global", "search_result")


def test_private_fetch_reasons_distinguish_host_failures_without_logging_exception_text(monkeypatch):
    items = [source("a.edu/course"), source("b.edu/apply"), source("c.edu/over-budget")]
    items[0].name = items[1].name = "Discovery: SSL Summer School"

    def fetch(src):
        if src is items[0]:
            raise ValueError("403 Client Error: https://a.edu/timeout?private=123")
        raise TimeoutError("read timed out")

    monkeypatch.setattr(cli, "fetch_discovery_page", fetch)
    reasons = {}
    pages, _ = cli._collect_discovery_sources(items[:2], max_workers=3, failure_reasons=reasons)
    rows = discovery_outcomes([s.url for s in items], set(), items[:2], pages, [], [], [], [],
                              failure_reasons=reasons)
    assert [row.get("failure_reason") for row in rows] == ["http_403", "timeout", None]
    assert rows[2]["outcome"] == "page_budget"
    assert "private" not in str(rows) and "timed out" not in str(rows)


def test_distinct_hosts_overlap_but_siblings_do_not_and_scan_date_is_preserved(monkeypatch):
    sources = list(map(source, ("a.edu/1", "b.edu/2", "c.edu/3", "www.a.edu/4", "b.edu/5")))
    other_finished = Event()
    first_finished = Event()
    observed = {}

    def fetch(src):
        observed[src.name] = current_date()
        if src is sources[0]:
            assert other_finished.wait(3)
            first_finished.set()
        if src is sources[1]:
            other_finished.set()
        if src is sources[3]:
            assert first_finished.is_set()
        if src in (sources[2], sources[4]):
            raise ValueError("invalid response")
        return src

    monkeypatch.setattr(cli, "fetch_discovery_page", fetch)
    with evaluation_date(date(2028, 1, 1)):
        pages, errors = cli._collect_discovery_sources(sources, max_workers=8)
    assert observed == {src.name: date(2028, 1, 1) for src in sources}
    assert pages == [sources[0], sources[1], sources[3]]
    assert errors == ["c.edu/3: invalid response", "b.edu/5: invalid response"]


def test_worker_limit_and_serial_order(monkeypatch):
    sources = list(map(source, ("a.edu/1", "b.edu/2", "a.edu/3", "c.edu/4", "d.edu/5")))
    attempts = []
    lock = Lock()
    active = peak = 0
    ready = Event()

    def fetch(src):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(active, peak)
            attempts.append(src)
            if active == 3:
                ready.set()
        assert ready.wait(3)
        with lock:
            active -= 1
        return src

    monkeypatch.setattr(cli, "fetch_discovery_page", fetch)
    assert cli._collect_discovery_sources([], max_workers=8) == ([], [])
    assert cli._collect_discovery_sources(sources, max_workers=8) == (sources, [])
    assert peak == 3 and len(attempts) == len(sources)
    attempts.clear()
    assert cli._collect_discovery_sources(sources, max_workers=1) == (sources, [])
    assert attempts == sources
