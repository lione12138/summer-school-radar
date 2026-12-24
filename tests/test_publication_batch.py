"""Exercises the same public outputs for a scan and an offline refresh."""
import json
from dataclasses import replace
from datetime import date, timedelta

from research_school_radar.cli import run_status_refresh
from research_school_radar.filter import apply_hard_filters
from research_school_radar.publication_batch import finalize_publication, needs_audit
from research_school_radar.publication import approved_scanner_records
from research_school_radar.run_date import evaluation_date
from research_school_radar.site import write_site
from research_school_radar.record_audit import RecordAuditConfig, run_record_audit
from test_record_audit import PROFILE, StubClient, _candidate, _page


def _announcement():
    candidate = _candidate()
    candidate.source_layer = "1"
    candidate.application_opens = date.today()
    candidate.opening_evidence = f"Applications open {candidate.application_opens}."
    candidate.deadline_status = "not_open"
    return apply_hard_filters(candidate, PROFILE)


def _config(tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    (config / "profile.yaml").write_text(json.dumps(PROFILE))
    (config / "sources.yaml").write_text("sources: []")
    return config


def _published(site):
    return json.loads((site / "api/opportunities.json").read_text(encoding="utf-8"))["opportunities"]


def test_legacy_announcement_cannot_open_without_prior_audit(tmp_path):
    site = tmp_path / "site"
    write_site([_announcement()], [], site)
    config = _config(tmp_path)
    for _ in range(2):
        run_status_refresh(config, tmp_path / "data", site)
        assert _published(site) == []
        assert "<item>" not in (site / "feed.xml").read_text(encoding="utf-8")


def test_legacy_hidden_row_cannot_acquire_an_open_or_archive_page(tmp_path):
    site = tmp_path / "site"
    row = replace(_candidate(), deadline_status="uncertain", source_layer="1")
    config = _config(tmp_path)
    write_site([apply_hard_filters(row, PROFILE)], [], site)
    for day in (row.deadline, row.deadline + timedelta(days=1)):
        with evaluation_date(day):
            run_status_refresh(config, tmp_path / "data", site)
            assert _published(site) == []
            assert "<item>" not in (site / "feed.xml").read_text(encoding="utf-8")


def test_only_unchanged_audited_announcement_can_open(tmp_path):
    config = _config(tmp_path)
    site = tmp_path / "site"
    row = _announcement()
    audit = run_record_audit([row], [_page()], client=StubClient({"verdict": "pass", "issues": []}),
                             config=RecordAuditConfig(max_workers=1))
    write_site([row], [], site, record_audit_items=audit, profile=PROFILE)
    path = site / "candidates.json"
    approved = json.loads(path.read_text(encoding="utf-8"))
    approved["opportunities"][0]["title_zh"] = "翻译不改变审核事实"
    path.write_text(json.dumps(approved), encoding="utf-8")
    run_status_refresh(config, tmp_path / "data", site)
    assert len(_published(site)) == 1
    approved["opportunities"][0]["fee_evidence"] = "Different evidence"
    path.write_text(json.dumps(approved), encoding="utf-8")
    run_status_refresh(config, tmp_path / "data", site)
    assert _published(site) == []
    assert "<item>" not in (site / "feed.xml").read_text(encoding="utf-8")


def test_announcement_opening_deadline_and_expiry_use_one_day_and_one_approval(tmp_path):
    config = _config(tmp_path)
    site = tmp_path / "site"
    row = _announcement()
    row.application_opens = date(2099, 6, 1)
    row.opening_evidence = "Applications open June 1, 2099."
    with evaluation_date(row.application_opens - timedelta(days=1)):
        assert needs_audit(row)
        audit = run_record_audit([row], [_page()], client=StubClient({"verdict": "pass", "issues": []}),
                                 config=RecordAuditConfig(max_workers=1))
        write_site([row], [], site, record_audit_items=audit, profile=PROFILE)
        assert not _published(site)
    for day in [row.application_opens, row.deadline, row.deadline + timedelta(days=1)]:
        with evaluation_date(day):
            run_status_refresh(config, tmp_path / "data", site)
            record, = _published(site)
            assert record["application_status"] == ("open" if day <= row.deadline else "closed")
            assert ("<item>" in (site / "feed.xml").read_text(encoding="utf-8")) == (day <= row.deadline)


def test_missing_or_wrong_policy_audit_blocks_all_public_channels():
    row = _candidate()
    assert not finalize_publication([row], PROFILE, audit_items=[]).visible
    audit = run_record_audit([row], [_page()], client=StubClient({"verdict": "pass", "issues": []}),
                             config=RecordAuditConfig(max_workers=1))
    batch = finalize_publication([row], PROFILE, audit_items=audit)
    assert batch.visible == [row]
    assert not finalize_publication([row], {**PROFILE, "financial_access": {}}, previous=batch.audit).visible
    assert not finalize_publication([row], PROFILE, previous={}).visible


def test_one_edition_cannot_grant_other_sources_access_to_scanner_channels():
    row = replace(_candidate(), identity_key="one-school:2099", source_layer="1")
    lead = replace(row, source_layer="discovery", application_link="https://unscreened.example.org/")
    assert approved_scanner_records([row, lead], [row]) == [row]
    verified = replace(lead, discovery_verified=True)
    assert approved_scanner_records([row, lead], [verified]) == [verified]
    assert approved_scanner_records([lead], [replace(verified, application_link=row.application_link)]) == []
