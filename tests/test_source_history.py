"""Stable operational identity remains separate from provenance and audit identity."""

from dataclasses import replace
from datetime import date
import json
from pathlib import Path

import pytest

from research_school_radar import cli
from research_school_radar.empty_source_recovery import recovery_queries
from research_school_radar.models import Source
from research_school_radar.scan_health import build_source_health, status_refresh_manifest
from research_school_radar.scan_quality import attach_extraction_health
from research_school_radar.source_history import match_sources, validate_health_ids, with_snapshot_urls
from research_school_radar.source_schedule import deferred_sources


SCHOOL = Source("School", "https://school.example/events", "1", "global", "school",
                health_id="school", monthly_on_403=True)
FAILED = {
    "name": "Old name", "health_id": SCHOOL.health_id, "source_url": SCHOOL.url,
    "status": "failed", "last_attempt": "2027-01-01", "last_success": "2026-12-18",
    "consecutive_failures": 5, "coverage_stage": "http_403",
}


def _observe(source, previous, *, healthy=False, day="2027-01-03"):
    records = build_source_health(
        attempted_names=[source.name], succeeded_names={source.name} if healthy else set(),
        sources=[source], generated=day, previous=previous,
    )
    attach_extraction_health(records, {"per_source": {source.name: {"extracted_records": 0}}}, previous)
    return records[0]


def test_registry_pins_unique_health_keys_without_changing_collection_ids():
    path = Path("config/sources.yaml")
    rows = cli._load_all_sources(path)
    assert len({row["health_id"] for row in rows}) == len(rows)
    for source in cli._load_sources(path):
        assert source.health_id and source.source_id == (source.registry_id or source.collector or source.url)
    with pytest.raises(ValueError, match="Duplicate health_id"):
        validate_health_ids([rows[0], {**rows[1], "health_id": rows[0]["health_id"], "enabled": False}])
    with pytest.raises(ValueError, match="Invalid health_id"):
        validate_health_ids([{"health_id": "Unstable ID"}])
    with pytest.raises(ValueError, match="Duplicate source name"):
        validate_health_ids([rows[0], {**rows[1], "name": rows[0]["name"]}])


def test_renaming_preserves_real_observations_and_moving_url_forces_retry():
    prior = status_refresh_manifest({"mode": "full", "source_health": [FAILED]})
    today = date(2027, 1, 3)
    waiting = deferred_sources([SCHOOL], prior, today=today)[SCHOOL.name]
    assert waiting["previous_names"] == ["Old name"]
    assert waiting["last_attempt"] == FAILED["last_attempt"] and waiting["consecutive_failures"] == 5
    changed = replace(SCHOOL, name="New school", url="https://new.example/courses")
    assert not deferred_sources([changed], prior, today=today)
    record = _observe(changed, {"mode": "full", "source_health": [waiting]})
    assert record["name"] == changed.name and record["source_url"] == changed.url
    assert record["previous_names"] == ["Old name", "School"]
    assert record["last_success"] == FAILED["last_success"]
    assert record["consecutive_failures"] == 6 and record["observed_days"]["failed"] == 2
    assert "deferred_until" not in record and "previous_names" not in FAILED


def test_legacy_snapshot_links_to_previous_name_and_retains_empty_history():
    legacy = {"mode": "full", "source_health": [{
        "name": "Legacy", "status": "healthy", "last_attempt": "2027-01-01",
        "consecutive_empty_scans": 4, "extracted_records": 0,
    }]}
    old = with_snapshot_urls(legacy, [{"name": "Legacy", "url": SCHOOL.url}])
    assert "source_url" not in legacy["source_health"][0]
    record = _observe(SCHOOL, old, healthy=True)
    assert record["previous_names"] == ["Legacy"] and record["health_id"] == "school"
    assert record["consecutive_empty_scans"] == 5 and record["observed_days"]["empty"] == 2
    renamed = replace(SCHOOL, name="New school", url="https://new.example/")
    plan = recovery_queries([renamed], {"mode": "full", "source_health": [record]}, today=date(2027, 1, 4))
    assert plan[0][0] == renamed and "site:new.example" in plan[0][1]


def test_conflicts_do_not_share_observations():
    different = {**FAILED, "name": SCHOOL.name, "health_id": "unrelated"}
    assert not match_sources([SCHOOL], [different])
    assert not match_sources([SCHOOL], [FAILED, FAILED])
    assert not match_sources([SCHOOL], [{"name": SCHOOL.name}, {"name": "Another", "url": SCHOOL.url}])
    renamed = replace(SCHOOL, name="Renamed", health_id="second")
    assert not match_sources([SCHOOL, renamed], [{"name": SCHOOL.name, "url": SCHOOL.url}])
    assert _observe(SCHOOL, {"mode": "full", "source_health": [different]})["consecutive_failures"] == 1


def test_status_refresh_reconciles_by_id_with_new_name_and_url(tmp_path):
    config, existing = tmp_path / "sources.yaml", tmp_path / "sources.json"
    config.write_text(json.dumps({"sources": [{
        "name": SCHOOL.name, "health_id": SCHOOL.health_id, "url": "https://new.example/", "notes": "Same",
    }]}), encoding="utf-8")
    existing.write_text(json.dumps([{
        "name": FAILED["name"], "health_id": SCHOOL.health_id, "url": SCHOOL.url,
        "notes": "Same", "notes_zh": "翻译", "health": {"status": "healthy"},
    }]), encoding="utf-8")
    merged = cli._load_existing_site_sources(existing, config, {"mode": "full", "source_health": [FAILED]})
    assert merged[0]["health"]["status"] == "failed"
    assert merged[0]["health"]["name"] == SCHOOL.name and merged[0]["notes_zh"] == "翻译"
    assert merged[0]["health"]["previous_names"] == [FAILED["name"]]
    assert merged[0]["url"] != merged[0]["health"]["source_url"] == SCHOOL.url
