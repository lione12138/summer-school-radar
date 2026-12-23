import json
from pathlib import Path

import pytest

from research_school_radar.discovery_benchmark import evaluate


def test_rank_is_by_edition_not_raw_pages_and_preserves_query_ids():
    event = "https://www.uni.edu/school?id=27"
    alt = "https://uni.edu/apply/"
    dates = dict(start="2027-06-01", end="2027-06-05", deadline="2027-03-01")
    gold = {"as_of": "2026-12-23", "programmes": [
        dict(id="one", url=event, aliases=[alt], **dates),
        dict(id="two", url="https://uni.edu/school?id=28", aliases=[], **dates),
        dict(id="three", url="https://lab.edu/2027", aliases=[], **dates),
    ]}
    found = event + "&utm_source=feed#here"
    capture = {"generated": "2026-12-23", "results": [{"url": found}, {"url": alt}, {"url": alt}],
               "accepted_urls": [found, alt], "outcomes": [
                   {"url": found, "fetched": True, "extracted": True, "audited": True,
                    "outcome": "published", "start_date": dates["start"], "end_date": dates["end"],
                    "deadline": dates["deadline"]},
                   {"url": alt, "outcome": "known_source_page"},
                   {"url": "https://lab.edu/2027", "linked_from": found, "fetched": True,
                    "outcome": "published", "start_date": "2026-06-01"},
               ]}
    result = evaluate(gold, capture)
    assert result["hits"] == {"search": 1, "accepted": 1, "fetched": 2, "extracted": 1, "audited": 1, "published": 1}
    assert result["recall"]["published"] == 0.3333
    assert result["misses"]["published"] == ["three", "two"]
    assert result["edition_mismatch"] == ["three"]
    assert result["recall"]["fetched"] == 0.6667
    del capture["outcomes"]
    assert evaluate(gold, capture)["hits"]["audited"] is None
    gold["programmes"][1]["aliases"].append(alt)
    with pytest.raises(ValueError):
        evaluate(gold, capture)


def test_missing_search_is_not_reported_as_zero_and_gold_is_complete():
    gold = json.loads(Path("benchmarks/discovery-2026-12.json").read_text(encoding="utf-8"))
    assert len(gold["programmes"]) == 12
    assert all(p["evidence"] and p["title"] for p in gold["programmes"])
    assert evaluate(gold, {"results": [], "accepted_urls": []})["recall"]["search"] is None
    r = evaluate(gold, {"results": [{"url": "https://unrelated.edu/a"}], "accepted_urls": []})
    assert r["recall"]["search"] == 0
    assert r["recall"]["published"] is None
