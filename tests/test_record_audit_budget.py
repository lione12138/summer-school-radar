from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.ai_cache import AICache
from research_school_radar.record_audit import RecordAuditConfig, audit_key, run_record_audit
from research_school_radar.run_date import evaluation_date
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
