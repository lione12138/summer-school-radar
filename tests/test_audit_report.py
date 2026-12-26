from __future__ import annotations

import json

from research_school_radar.audit_report import build_audit_report, render_markdown, write_audit_report


def test_provider_and_live_edition_scores_come_from_matching_capture_only(tmp_path):
    site = tmp_path / "site"
    _write_json(site / "scan-manifest.json", {
        "generated": "2026-12-23",
        "ai": {"broad_discovery_enabled": True, "broad_discovery_provider": "brave",
               "broad_discovery": {"results": 1, "queries": 24, "official_resolution_queries": 8, "query_round": 7}},
        "quality": {"coverage_stages": {"collector_empty": 2}},
    })
    capture = {"generated": "2026-12-23", "query_round": 7,
               "provider_metrics": {"brave": {"queries": 24, "results": 1, "accepted": 0}},
               "provider_contribution": {"observed": ["brave"], "prior": None, "editions": {"private-id": ["brave"]}},
               "family_metrics": {"east_asia": {"queries": 2, "results": 7, "accepted": 3, "published": 0}},
               "results": [{"url": "https://training.vbc.ac.at/summer-school/"}],
               "accepted_urls": [], "outcomes": []}
    path = tmp_path / "reports/2026-12-23.discovery.json"
    _write_json(path, capture)
    report = build_audit_report(site)
    assert report["source_scan"]["stages"] == {"collector_empty": 2}
    assert report["discovery_sample"]["hits"]["search"] == 1
    assert "| Brave | Search queries | 24 |" in render_markdown(report)
    assert "| Brave | Official resolution queries | 8 |" in render_markdown(report)
    assert "1/12" in render_markdown(report)
    assert "| east_asia | 2 | — | 7 | 3 | — | — | — | — | 0 |" in render_markdown(report)
    assert "| brave | 24 | — | 1 | 0 |" in render_markdown(report)
    assert "| brave | 1 | — | — |" in render_markdown(report)
    assert "private-id" not in json.dumps(report)
    _write_json(path, {**capture, "query_round": 6})
    mismatched = build_audit_report(site)
    assert not mismatched.get("discovery_sample")
    assert "family_metrics" not in mismatched
    assert "provider_metrics" not in mismatched
    assert "provider_contribution" not in mismatched
    assert mismatched["discovery_sample_status"] == "capture_mismatch"


def _write_json(path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_rolling_provider_measurement_requires_four_consecutive_capture_rounds(tmp_path, capsys):
    from research_school_radar.audit_report import log_provider_counts
    site = tmp_path / "site"
    _write_json(site / "scan-manifest.json", {
        "generated": "2026-12-27",
        "ai": {"broad_discovery_enabled": True, "broad_discovery_provider": "serper+brave",
               "broad_discovery": {"results": 1, "query_round": 4}},
    })
    for number, day in enumerate(range(24, 28), 1):
        provider = "brave" if number % 2 else "serper"
        _write_json(tmp_path / f"reports/2026-12-{day}.discovery.json", {
            "generated": f"2026-12-{day}", "query_round": number,
            "results": [{"url": "https://uni.edu/a"}], "outcomes": [], "family_metrics": {},
            "provider_contribution": {
                "prior_date": f"2026-12-{day - 1}", "prior": [] if number == 1 else ["repeat"],
                "observed": [provider], "editions": {"repeat": [provider]},
            },
        })
    report = build_audit_report(site)
    assert report["provider_contribution"]["known"] == 1
    assert report["provider_rotation"]["new"] == report["provider_rotation"]["shared_new"] == 1
    assert "over four scans" in render_markdown(report)
    folder = tmp_path / "reports"
    capture = json.loads((folder / "2026-12-27.discovery.json").read_text(encoding="utf-8"))
    log_provider_counts(folder, capture)
    log = capsys.readouterr().out
    assert "(scan)" in log and "(four_scans)" in log
    assert '"shared_new": 1' in log and "repeat" not in log and "uni.edu" not in log
    _write_json(tmp_path / "reports/2026-12-26.discovery.json", {"generated": "2026-12-26", "query_round": 4})
    assert "provider_rotation" not in build_audit_report(site)
    log_provider_counts(folder, capture)
    assert "(four_scans)" not in capsys.readouterr().out


def test_report_distinguishes_rolling_recall_from_no_search_or_expired_sample(tmp_path):
    site = tmp_path / "site"

    def search_report(day, queries=24):
        _write_json(site / "scan-manifest.json", {
            "generated": day,
            "ai": {"broad_discovery_enabled": True, "broad_discovery": {
                "queries": queries, "results": 1, "query_round": 3,
            }},
        })
        _write_json(tmp_path / f"reports/{day}.discovery.json", {
            "generated": day, "query_round": 3, "accepted_urls": [], "outcomes": [],
            "results": [{"url": "https://training.vbc.ac.at/summer-school/"}],
        })
        return build_audit_report(site)

    measured = search_report("2027-01-04")
    markdown = render_markdown(measured)
    assert "10 of 12" in markdown and "2 expired" in markdown and "2027-01-10" in markdown
    assert "search · 1/10" in markdown and "published · 0/10" in markdown
    assert measured["discovery_sample"]["excluded_expired"] == 2
    assert measured["discovery_holdout"]["sample_size"] == 8
    assert "Holdout recall" in markdown and "search · 0/8" in markdown
    assert measured["discovery_regional"]["sample_size"] == 6
    assert "Regional recall" in markdown and "search · 0/6" in markdown
    for report, reason in ((search_report("2027-01-04", 0), "no_queries"),
                           (search_report("2027-02-02"), "expired")):
        message = render_markdown(report)
        assert f"Sample recall unavailable ({reason})" in message
        original, _, holdout = message.partition("## Holdout recall")
        assert "search ·" not in original and "published ·" not in original
        if reason == "expired":
            assert report["discovery_holdout"]["sample_size"] == 1 and "search · 0/1" in holdout
        assert not report.get("discovery_sample")
    assert "12 expired" in message


def test_build_audit_report_summarizes_search_and_ai_outputs(tmp_path) -> None:
    site_dir = tmp_path / "site"
    previous = tmp_path / "data" / "latest_candidates.json"
    _write_json(
        site_dir / "scan-manifest.json",
        {
            "generated": "2026-07-14",
            "mode": "full",
            "healthy": True,
            "source_coverage": {"attempted": 10, "succeeded": 9, "success_ratio": 0.9},
            "source_health": [{"name": "A", "status": "failed"}],
            "ai": {
                "broad_discovery_enabled": True,
                "broad_discovery_provider": "serper",
                "broad_discovery": {
                    "queries": 3,
                    "results": 15,
                    "unique_results": 12,
                    "pages_fetched": 10,
                    "candidates_extracted": 4,
                    "candidates_fully_qualified": 1,
                },
            },
        },
    )
    candidate = {"failed_hard_conditions": [], "sessions": [{"name": "Session 1"}]}
    _write_json(
        site_dir / "candidates.json",
        {"opportunities": [candidate], "scanner_opportunities": [candidate]},
    )
    _write_json(previous, {"scanner_opportunities": [candidate, candidate]})
    _write_json(
        site_dir / "semantic_chunks.json",
        {"items": [{"page_url": "https://example.org/a"}, {"page_url": "https://example.org/a"}], "warnings": [],
         "metadata": {"pages_considered": 7, "pages_without_blocks": 2, "early_rejections": {"past_candidate": 1},
                      "pre_cap_filter": {"pages_before": 4, "pages_after": 3}}},
    )
    _write_json(
        site_dir / "ai_extractions.json",
        {
            "provider": "deepseek",
            "model": "deepseek-v4-flash",
            "warnings": [],
            "metadata": {
                "page_prefilter": {"pages_before": 3, "pages_after": 1, "pages_rejected": 2},
                "follow_up": {
                    "enabled": True,
                    "search_provider": "brave",
                    "search_queries": 2,
                    "pages_fetched": 1,
                    "opportunities_considered": 1,
                    "opportunities_reprocessed": 1,
                }
            },
            "items": [
                {
                    "validated_confidence": "high",
                    "validation_warnings": ["uncertain_location"],
                    "follow_up": {
                        "missing_fields_before": ["application_deadline", "fee"],
                        "re_extracted": True,
                    },
                    "llm_extraction": {
                        "application_deadline": {"value": "2026-08-01"},
                        "fee": {"value": "unknown"},
                    },
                }
            ],
        },
    )
    _write_json(
        site_dir / "translation-status.json",
        {"enabled": True, "provider": "deepseek", "translated": 1, "cache_hits": 2, "warnings": []},
    )
    _write_json(
        site_dir / "record-audit.json",
        {
            "provider": "deepseek",
            "model": "deepseek-v4-flash",
            "requested_records": 1,
            "audited_records": 1,
            "rejected_records": 0,
            "cache_hits": 0,
            "warnings": [],
            "items": [{"verdict": "needs_correction", "issues": [{"field": "organizer"}]}],
        },
    )

    report = build_audit_report(site_dir, previous_json=previous)

    assert report["source_scan"]["failed_sources"] == 1
    assert report["discovery"]["unique_results"] == 12
    assert report["candidates"]["retention_ratio"] == 0.5
    assert report["semantic"] == {"chunks": 2, "pages": 1, "warnings": 0}
    assert report["retrieval"]["pre_cap_filter"]["pages_after"] == 3
    assert report["retrieval"]["pages_without_blocks"] == 2
    assert report["retrieval"]["early_rejections"] == {"past_candidate": 1}
    assert report["deepseek"]["critical_field_completion"]["application_deadline"] == 1
    assert report["deepseek"]["critical_field_completion"]["fee"] == 0
    assert report["deepseek"]["validation_warnings"] == {"uncertain_location": 1}
    assert report["deepseek"]["page_prefilter"]["pages_rejected"] == 2
    assert report["refinement"]["queries"] == 2
    assert report["refinement"]["fields_gained"] == 1
    assert report["refinement"]["field_gains"]["application_deadline"] == 1
    assert report["record_audit"]["audited"] == 1
    assert report["record_audit"]["issues"] == 1
    assert all(report["review_signals"].values())
    assert "Serper" in render_markdown(report)


def test_audit_report_records_missing_artifacts_and_writes_both_formats(tmp_path) -> None:
    report = build_audit_report(tmp_path / "site", previous_json=None)

    json_path, markdown_path = write_audit_report(report, tmp_path / "audit")

    assert "scan-manifest.json" in report["missing_artifacts"]
    assert report["review_signals"]["complete_artifacts"] is False
    assert json.loads(json_path.read_text(encoding="utf-8"))["schema_version"] == 1
    assert "Missing Artifacts" in markdown_path.read_text(encoding="utf-8")
