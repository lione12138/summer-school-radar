from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.ai_cache import AICache
from research_school_radar.record_audit import RecordAuditConfig, audit_key, load_record_audit_config, run_record_audit
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import ROOT
from test_record_audit import StubClient, _candidate, _page


def _records():
    first = _candidate()
    url = "https://example.org/other"
    second = replace(first, identity_key="other", source_url=url, application_link=url)
    return [first, second], [_page(), replace(_page(), url=url)]


def test_max_records_only_limits_uncached_audits(tmp_path):
    rows, pages = _records()
    client = StubClient({"verdict": "pass", "issues": []})
    cache = AICache(enabled=True, directory=tmp_path)
    config = RecordAuditConfig(max_records=1)
    run_record_audit(rows[:1], pages, client=client, config=config, cache=cache)
    items = run_record_audit(rows, pages, client=client, config=config, cache=cache)
    assert [item["audit_key"] for item in items] == [audit_key(row) for row in rows]
    assert [item["cache_hit"] for item in items] == [True, False]
    again = run_record_audit(rows[::-1], pages, client=client, config=replace(config, max_records=0), cache=cache)
    assert [item["cache_hit"] for item in again] == [True, True]
    assert client.calls == 2


def test_over_budget_fails_before_any_paid_audit():
    rows, pages = _records()
    client = StubClient({"verdict": "pass", "issues": []})
    with pytest.raises(RuntimeError, match=r"2 uncached.*max_records=1"):
        run_record_audit(rows, pages, client=client, config=RecordAuditConfig(max_records=1))
    assert client.calls == 0


def test_production_budget_covers_registry_expansion_and_stops_before_301st_cold_record(tmp_path):
    config = replace(load_record_audit_config(ROOT / "config/ai.yaml"), max_workers=1)
    client = StubClient({"verdict": "pass", "issues": []})
    base = _candidate()
    rows = [replace(base, identity_key=str(i), source_url=f"https://example.org/call/{i}",
                    application_link=f"https://example.org/call/{i}") for i in range(301)]
    pages = [replace(_page(), url=row.source_url) for row in rows]
    with evaluation_date(date(2099, 6, 29)):
        with pytest.raises(RuntimeError, match=r"301 uncached.*No model audits"):
            run_record_audit(rows, pages, client=client, config=config)
        assert client.calls == 0
        cache = AICache(enabled=True, directory=tmp_path)
        cold = run_record_audit(rows[:266], pages, client=client, config=config, cache=cache)
        assert len(cold) == client.calls == 266
        # Reproduce the 82 reusable and 184 new reviews in the Dec 29 scan.
        mixed = [*rows[:82], *(replace(c, title="Revised programme") for c in rows[82:266])]
        result = run_record_audit(mixed, pages, client=client, config=config, cache=cache)
        assert sum(item["cache_hit"] for item in result) == 82
        assert len(result) == 266 and client.calls == 266 + 184
        assert [item["audit_key"] for item in result] == [audit_key(row) for row in mixed]
        assert config.max_records == 300


def test_audit_workers_use_run_day_and_cached_facts_expire_at_deadline(tmp_path):
    rows, pages = _records()
    client = StubClient({"verdict": "pass", "issues": []})
    cache = AICache(enabled=True, directory=tmp_path)
    config = RecordAuditConfig(max_records=2, max_workers=2)
    with evaluation_date(date(2099, 6, 29)):
        run_record_audit(rows, pages, client=client, config=config, cache=cache)
    assert all("The audit date is 2099-06-29" in prompt for prompt in client.prompts)
    with evaluation_date(date(2099, 6, 30)):
        same = run_record_audit(rows, pages, client=client, config=config, cache=cache)
    assert all(item["cache_hit"] for item in same)
    with evaluation_date(date(2099, 7, 2)):
        expired = run_record_audit(rows, pages, client=client, config=config, cache=cache)
    assert all(not item["cache_hit"] and item["gate_publication"] for item in expired)
    assert client.calls == 4
