import json

import pytest

from research_school_radar.discovery_coverage import compare


@pytest.fixture
def batch(tmp_path):
    day, start, end, deadline = "2026-12-27", "2027-07-01", "2027-08-31", "2027-01-11"
    base = "https://example.edu/course"
    gold = {"as_of": day, "programmes": [
        {"id": "summer", "url": base, "aliases": [base + "/apply"],
         "deadline": deadline, "start": start, "end": end},
        {"id": "missing", "url": base + "-2", "deadline": deadline, "start": start, "end": end},
    ]}
    path = tmp_path / "sample.json"
    path.write_text(json.dumps(gold), encoding="utf-8")
    hits = [base + "/apply", base + "-2"]
    capture = {"generated": day, "query_round": 3, "results": [{"url": u} for u in hits],
               "accepted_urls": hits, "outcomes": [
                   {"url": hits[0], "outcome": "page_budget"},
                   {"url": hits[1], "outcome": "fetch_failed", "failure_reason": "timeout"}]}
    manifest = {"generated": day, "ai": {"broad_discovery": {"query_round": 3, "results": 2}}}
    record = {"edition_id": "open", "source_url": base, "application_status": "open", "start_date": start,
              "end_date": end, "application_deadline": deadline}
    directory = {"generated": day, "opportunities": [record, dict(record, edition_id="other", start_date="2027-06-01")]}
    return dict(capture=capture, manifest=manifest, directory=directory, references={"example": ("Test", path)})


def test_existing_call_survives_alias_budget_and_id_changes(batch):
    item = batch["directory"]["opportunities"][0]
    previous = dict(batch["directory"], opportunities=[
        dict(item, source_url=item["source_url"] + "?utm_source=archive", edition_id="old"),
    ])
    data = compare(previous=previous, **batch)
    assert data["directory_matches"] == data["already_listed"] == ["summer"]
    assert data["newly_listed"] == [] and data["search_gaps"] == ["missing"]
    assert data["directory_recall"] == 0.5
    assert data["search_outcomes"] == {"missing": ["fetch_failed/timeout"], "summer": ["page_budget"]}
    assert compare(**batch)["newly_listed"] is None
    assert compare(previous=dict(previous, opportunities=[]), **batch)["newly_listed"] == ["summer"]


def test_conflicting_track_or_date_cannot_count_as_a_new_edition(batch):
    rows = batch["directory"]["opportunities"]
    rows.append(dict(rows[0], edition_id="second"))
    assert compare(**batch)["ambiguous"] == ["summer"]
    old = dict(batch["directory"], opportunities=list(rows))
    rows.pop()
    assert compare(previous=old, **batch)["newly_listed"] == []
    rows[0]["application_deadline"] = "2027-01-10"
    assert not compare(**batch)["directory_matches"]
    rows[1].update(start_date="2027-07-01", application_status="closed")
    assert not compare(**batch)["directory_matches"]


def test_session_match_requires_one_real_schedule_with_its_own_deadline(batch):
    row = batch["directory"]["opportunities"][0]
    first = {"name": "A", "start_date": "2027-06-01", "end_date": "2027-06-30",
             "application_deadline": "2027-01-20"}
    second = {"name": "B", "start_date": row["start_date"], "end_date": row["end_date"],
              "application_deadline": row["application_deadline"]}
    row.update(sessions=[first, second], start_date=first["start_date"],
               application_deadline=first["application_deadline"])
    report = compare(**batch)
    assert report["directory_matches"] == ["summer"] and report["ambiguous"] == []
    # A matching outer window or sibling deadline must never complete a session.
    row.update(start_date=second["start_date"], application_deadline=second["application_deadline"])
    second["application_deadline"] = None
    assert compare(**batch)["directory_matches"] == []
    second["application_deadline"] = row["application_deadline"]
    row["sessions"].append(dict(second, name="C"))
    report = compare(**batch)
    assert report["directory_matches"] == [] and report["ambiguous"] == ["summer"]
    assert "summer" not in report["search_gaps"]


@pytest.mark.parametrize("field", ["official_url", "application_url"])
def test_conflicting_official_alias_cannot_establish_a_match_or_gain(batch, field):
    row = batch["directory"]["opportunities"][0]
    original = dict(row)
    row[field] = row["source_url"] + "/apply?utm_source=site"
    assert compare(**batch)["directory_matches"] == ["summer"]
    row[field] = row["source_url"] + "-2"
    report = compare(**batch)
    assert report["directory_matches"] == [] and report["ambiguous"] == ["missing", "summer"]
    previous = dict(batch["directory"], opportunities=[dict(row)])
    row.update(original)
    row.pop(field)
    assert compare(previous=previous, **batch)["newly_listed"] == []


def test_directory_counts_curated_entries_and_new_tracks_once_even_outside_the_sample(batch):
    current = batch["directory"]
    existing, other = current["opportunities"]
    existing["programme_id"] = "curated-call"
    existing["source_url"] = "https://university.edu/current"
    previous = dict(current, opportunities=[dict(existing, edition_id="curated",
                    source_url="https://university.edu/previous", application_deadline="2027-01-09")])
    batch["capture"]["outcomes"].extend([
        {"url": existing["source_url"], "outcome": "published", "edition_id": "open"},
        {"url": other["source_url"], "outcome": "published", "tracks": [
            {"outcome": "published", "identity_key": "other"},
            {"outcome": "audit_rejected", "identity_key": "unverified"},
        ]},
        {"url": other["source_url"], "outcome": "published", "start_date": other["start_date"],
         "end_date": other["end_date"]},
    ])
    batch["capture"]["rechecks"] = [{"url": "https://uni.edu", "outcome": "published", "edition_id": "else"}]
    assert compare(**batch)["search_inventory"]["added"] is None
    result = compare(previous=previous, **batch)["search_inventory"]
    assert result == {"reached": ["open", "other"], "known": ["open"], "added": ["other"],
                      "ambiguous": [], "unmatched_outcomes": 0}


def test_shared_date_and_document_does_not_establish_a_new_track_or_a_legacy_match(batch):
    current = batch["directory"]
    row = current["opportunities"][0]
    previous = dict(current, opportunities=[dict(row, source_url=row["source_url"] + "?utm_source=mail")])
    current["opportunities"].append(dict(row, edition_id="parallel"))
    hit = dict(url=row["source_url"], outcome="published", start_date=row["start_date"], end_date=row["end_date"])
    batch["capture"]["outcomes"].extend([hit, dict(hit, edition_id="parallel"), dict(hit, edition_id="gone")])
    result = compare(previous=previous, **batch)["search_inventory"]
    assert result["reached"] == result["ambiguous"] == ["parallel"]
    assert result["unmatched_outcomes"] == 2
    assert result["known"] == result["added"] == []


@pytest.mark.parametrize("field,value", [("generated", "2026-12-26"), ("query_round", 2), ("results", [])])
def test_cannot_mix_runs_or_treat_missing_search_as_zero(batch, field, value):
    batch["capture"][field] = value
    with pytest.raises(ValueError, match="matching"):
        compare(**batch)
