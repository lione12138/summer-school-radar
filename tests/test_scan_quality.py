from dataclasses import replace

from research_school_radar.extract import sample_candidate
from research_school_radar.models import Source
from research_school_radar.scan_quality import attach_extraction_health, build_scan_quality


def test_exclusion_does_not_turn_extraction_into_a_failed_source():
    source = Source("A", "https://course.example.edu/", "1", "EU", "research_training_provider")
    item = replace(sample_candidate({}), source_url=source.url)
    metrics = build_scan_quality([], [], [source], [], extracted=[item], retained=[])
    assert metrics["scanner_signals"] == {"A": "excluded_by_override"}
    row = metrics["per_source"]["A"]
    assert row["extracted_records"] == 1
    assert row["scanner_records"] == row["public_open_records"] == 0
    deduped = build_scan_quality([], [], [source], [], extracted=[item], retained=[item])
    assert "A" not in deduped["scanner_signals"]


def test_fixed_discovery_programme_gets_extraction_credit_without_public_credit():
    source = Source("Official school", "https://school.example.edu/", "discovery", "global",
                    "research_training_provider", programme_key="winter-school")
    candidate = replace(sample_candidate({}), source_layer="discovery", programme_key=source.programme_key,
                        source_url=source.url, registry_id="", discovery_verified=False)
    metrics = build_scan_quality([candidate], [candidate], [source], [])
    health = [{"name": source.name, "status": "healthy"}]
    attach_extraction_health(health, metrics, {"mode": "full", "source_health": [
        {"name": source.name, "consecutive_empty_scans": 2}
    ]})
    assert health[0]["extracted_records"] == health[0]["scanner_records"] == 1
    assert health[0]["public_open_records"] == health[0]["consecutive_empty_scans"] == 0
    assert candidate.source_layer == "discovery" and not candidate.discovery_verified


def test_discovery_never_credits_ambiguous_unrelated_or_trusted_sources():
    source = Source("Official school", "https://school.example.edu/?content/22", "discovery",
                    "global", "research_training_provider", programme_key="winter-school")
    candidate = replace(sample_candidate({}), source_layer="discovery", source_url=source.url,
                        registry_id="", programme_key=source.programme_key)
    for owners, row in [
        ([source, replace(source, name="Second school")], candidate),
        ([source], replace(candidate, programme_key="other")),
        ([source], replace(candidate, source_url="https://school.example.edu/?content/23")),
        ([source], replace(candidate, source_url=source.url + "#other")),
        ([replace(source, layer="1")], candidate),
    ]:
        counts = build_scan_quality([row], [], owners, [])["per_source"]
        assert counts[source.name]["extracted_records"] == 0
        assert counts["discovery"]["extracted_records"] == 1
