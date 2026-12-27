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


@pytest.mark.parametrize("field,value", [("generated", "2026-12-26"), ("query_round", 2), ("results", [])])
def test_cannot_mix_runs_or_treat_missing_search_as_zero(batch, field, value):
    batch["capture"][field] = value
    with pytest.raises(ValueError, match="matching"):
        compare(**batch)
