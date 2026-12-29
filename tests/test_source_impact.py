from copy import deepcopy
import json
import subprocess
import sys

import pytest

from research_school_radar.source_impact import main, source_impact


def observed(key, *, records=0, public=0, **fields):
    return dict(health_id=key, name=key.title(), status="healthy", extracted_records=records,
                scanner_records=records, public_open_records=public) | fields


def full(*rows, day="2026-12-29", extra=None):
    return dict(mode="full", generated=day, healthy=True, source_health=list(rows),
                quality={"per_source": extra or {}})


def test_measure_production_by_source_identity_without_recounting_old_attempts_or_search():
    prior = full(observed("lab", records=1, public=1), observed("old"), day="2026-12-27")
    current = full(
        dict(observed("lab", records=2), name="New lab title"),
        observed("new", records=3, public=2),
        observed("later", records=10, public=10, deferred_until="2027-01-01"),
        observed("cached", status="failed", stale_if_error=True, records=1, public=1),
        extra={"discovery": {"scanner_records": 3, "public_open_records": 2}},
    )
    initial = deepcopy(current)
    report = source_impact(current, previous=prior)
    assert current == initial
    assert report["registered"]["sources"] == 4
    assert report["registered"]["attempted"] == 3
    assert report["registered"]["deferred"] == 1
    assert report["registered"]["healthy"] == 2
    assert report["registered"]["public_open_records"] == 3
    assert report["registered"]["fresh_public_open_records"] == 2
    assert report["other"]["discovery"]["public_open_records"] == 2
    assert report["added"]["sources"] == 3 and report["added"]["producing_sources"] == 2
    assert report["continuing"]["sources"] == 1
    assert report["continuing"]["scanner_records"] == 2
    assert report["continuing_previous"]["public_open_records"] == 1
    assert report["removed"]["sources"] == 1
    assert report["totals"] == {"scanner_records": 9, "public_open_records": 5}
    assert report["registered"]["public_open_records"] - report["registered"]["fresh_public_open_records"] == 1
    assert report["open_record_change"] == {
        "added": 3, "continuing": -1, "removed": 0, "discovery": 2, "unattributed": 0, "net": 4,
    }


def test_refresh_preserves_full_scan_day_and_new_registry_entries_remain_unmeasured():
    snapshot = full(observed("one"), observed("disabled"))
    refresh = {"mode": "status-refresh", "generated": "2026-12-30", "source_scan": snapshot}
    registry = [{"health_id": "one", "name": "New title"},
                {"health_id": "two", "name": "Two"},
                {"health_id": "disabled", "name": "Disabled", "enabled": False}]
    impact = source_impact(refresh, registry=registry)
    assert impact["generated"] == "2026-12-29"
    assert impact["registry"] == {"active": 2, "matched": 1, "not_in_scan": 1, "no_longer_active": 1}
    assert "added" not in impact


def test_compare_tracks_net_change_when_a_new_source_replaces_an_old_name():
    prior = full(observed("old", records=4, public=4), day="2026-12-28",
                 extra={"discovery": {"scanner_records": 2, "public_open_records": 1}})
    current = full(dict(observed("new", records=4, public=3), name="Old"),
                   extra={"unattributed": {"scanner_records": 2, "public_open_records": 1}})
    delta = source_impact(current, previous=prior)["open_record_change"]
    assert delta == {"added": 3, "continuing": 0, "removed": -4, "discovery": -1, "unattributed": 1, "net": -1}


@pytest.mark.parametrize("invalid", [
    {"mode": "offline-sample"}, {"mode": "status-refresh"}, {"healthy": False}, {"published": False},
    {"source_coverage": {"configured": 2}}, {"quality": {"public_open_records": 2}},
    {"source_coverage": {"attempted": 0}}, {"source_coverage": {"deferred": 1}},
    {"source_coverage": {"succeeded": 0, "failed": 1}},
    {"quality": {"per_source": None}},
    {"quality": {"per_source": {"A": {"public_open_records": 1}}}},
    {"quality": {"per_source": {"discovery": None}}},
    {"source_health": [observed("a", status="pending")]},
    {"quality": {"per_source": {"discovery": {"public_open_records": -1}}}},
    {"quality": {"scanner_records": 9}}, {"source_health": [observed("a"), observed("a")]},
])
def test_invalid_or_inconsistent_snapshots_cannot_support_comparisons(invalid):
    with pytest.raises(ValueError):
        source_impact(full(observed("a")) | invalid)


def test_cli_reads_bom_and_refuses_to_overwrite_inputs(tmp_path, monkeypatch, capsys):
    current, prior, config, out = (tmp_path / name for name in ("current.json", "old.json", "sources.yaml", "report.json"))
    current.write_text(json.dumps(full(observed("a", records=1, public=1))), encoding="utf-8-sig")
    prior.write_text(json.dumps(full(observed("a"), day="2026-12-28")), encoding="utf-8")
    config.write_text("sources: [{name: A, health_id: a}, {name: B, health_id: b}]", encoding="utf-8")
    argv = ["source_impact", "--current", str(current), "--previous", str(prior), "--registry", str(config), "--output"]
    monkeypatch.setattr(sys, "argv", [*argv, str(out)])
    main()
    result = json.loads(out.read_text(encoding="utf-8"))
    assert json.loads(capsys.readouterr().out) == result
    assert result["registry"]["not_in_scan"] == result["open_record_change"]["net"] == 1
    for path in (current, prior, config):
        before = path.read_bytes()
        monkeypatch.setattr(sys, "argv", [*argv, str(path)])
        with pytest.raises(SystemExit, match="2"):
            main()
        assert path.read_bytes() == before


def test_compare_against_previous_commit_reads_only_the_manifest(tmp_path, monkeypatch, capsys):
    current = tmp_path / "current.json"
    current.write_text(json.dumps(full(observed("a", records=1, public=1))), encoding="utf-8")
    config = tmp_path / "sources.yaml"
    config.write_text("sources: [{name: A, health_id: a}]", encoding="utf-8")
    sha = "ab" * 20
    argv = ["source_impact", "--current", str(current), "--registry", str(config), "--previous-commit"]
    calls = []

    def read_commit(cmd, **kwargs):
        calls.append(cmd)
        return json.dumps(full(observed("a"), day="2026-12-28")).encode()

    monkeypatch.setattr(subprocess, "check_output", read_commit)
    monkeypatch.setattr(sys, "argv", [*argv, sha])
    main()
    assert json.loads(capsys.readouterr().out)["open_record_change"]["net"] == 1
    assert calls == [["git", "show", f"{sha}:data/latest_scan_manifest.json"]]
    for invalid in ("--help", "HEAD", sha + ":config/sources.yaml"):
        monkeypatch.setattr(sys, "argv", [*argv, invalid])
        with pytest.raises(SystemExit, match="2"):
            main()
    assert len(calls) == 1
