"""An unusable audit must stop publication. An unsupported suggestion is discarded."""

import json

import pytest
from test_record_audit import PROFILE, StubClient, _candidate, _page

from research_school_radar.ai_cache import AICache
from research_school_radar.ai_output_validation import AIOutputValidationError, _validate_record_audit
from research_school_radar.publication_batch import finalize_publication
from research_school_radar.record_audit import RecordAuditConfig, run_record_audit, write_record_audit_sidecars


@pytest.mark.parametrize("response", [
    {}, {"verdict": "unsupported", "issues": []}, {"verdict": "pass"},
    {"verdict": "pass", "issues": {}}, {"verdict": "pass", "issues": [None]},
])
def test_broken_audit_is_retried_never_cached_and_stops_snapshot_replacement(tmp_path, response):
    c = _candidate()
    cache = AICache(enabled=True, directory=tmp_path / "cache")
    client = StubClient(response)
    config = RecordAuditConfig(max_attempts=2)
    items = run_record_audit([c], [_page()], client=client, config=config, cache=cache)
    assert client.calls == 2 and items[0]["gate_publication"]
    assert not finalize_publication([c], PROFILE, audit_items=items).visible
    path, *_ = write_record_audit_sidecars(
        items, site_dir=tmp_path, reports_dir=tmp_path, provider="deepseek", model="stub", requested_records=1,
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["warnings"] == items[0]["validation_warnings"]
    with pytest.raises(AIOutputValidationError, match="operational failure"):
        _validate_record_audit(payload)
    with pytest.raises(AIOutputValidationError, match="operational failure"):
        _validate_record_audit(dict(payload, warnings=[]))
    client.response = {"verdict": "pass", "issues": []}
    [valid] = run_record_audit([c], [_page()], client=client, config=config, cache=cache)
    assert not valid["cache_hit"] and not valid["gate_publication"]


def test_malformed_cached_result_is_a_miss(tmp_path):
    cache = AICache(enabled=True, directory=tmp_path)
    client = StubClient({"verdict": "pass", "issues": []})
    c, page = _candidate(), _page()
    run_record_audit([c], [page], client=client, config=RecordAuditConfig(), cache=cache)
    [cached] = (tmp_path / "record_audit").glob("*.json")
    cached.write_text("{}", encoding="utf-8")
    [fresh] = run_record_audit([c], [page], client=client, config=RecordAuditConfig(), cache=cache)
    assert client.calls == 2 and not fresh["cache_hit"]


def test_discarding_uncited_suggestion_does_not_suppress_trusted_approval():
    c = _candidate()
    client = StubClient({"verdict": "pass", "issues": [
        {"field": "deadline", "severity": "low", "reason": "Unsupported", "evidence_ids": ["E900"]},
    ]})
    items = run_record_audit([c], [_page()], client=client, config=RecordAuditConfig())
    assert items[0]["validation_warnings"] == ["record_audit_invalid_evidence:deadline"]
    assert finalize_publication([c], PROFILE, audit_items=items).visible == [c]
