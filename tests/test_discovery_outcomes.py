from dataclasses import replace
from datetime import date

from research_school_radar.discovery_benchmark import evaluate_rotation
from research_school_radar.discovery_outcomes import attribute_outcomes, discovery_outcomes, search_metrics
from research_school_radar.extract import sample_candidate
from research_school_radar.models import Page, Source
from research_school_radar.query_metrics import query_metrics
from research_school_radar.record_audit import audit_key
from research_school_radar.run_date import evaluation_date


def test_redirect_to_audited_registry_page_gets_no_discovery_audit():
    fixed = replace(sample_candidate({}), source_layer="1", identity_key="registered:2026")
    audit = {"source_url": fixed.source_url, "audit_key": audit_key(fixed)}
    row = {
        "url": "http://example.org/school", "resolved_url": fixed.source_url,
        "fetched": True, "extracted": False, "audited": True, "outcome": "unverified",
        "audit_fields": ["eligibility"],
    }
    result, = attribute_outcomes([row], [fixed], [audit], [fixed], enriched=[fixed])
    assert result["outcome"] == "no_extraction"
    assert not result["audited"] and "audit_fields" not in result
    assert row["audited"]  # Keep the original private capture intact for comparison.

    # A different programme on the same URL has its own audit identity.
    raw = replace(fixed, source_layer="discovery", identity_key="")
    merged = replace(raw, title="Hydrology Research School")
    own = {"source_url": raw.source_url, "audit_key": audit_key(merged), "gate_publication": True}
    result, = attribute_outcomes([row], [raw], [own, audit], [fixed], enriched=[merged])
    assert result["outcome"] == "audit_rejected" and result["audited"]


def test_search_totals_count_final_destinations_and_preserve_attempted_urls():
    school = replace(sample_candidate({}), source_layer="discovery", discovery_verified=True)
    audit = {"source_url": school.source_url, "audit_key": audit_key(school), "discovery_verified": True}
    sources = [Source("call", f"https://uni.edu/{path}", "discovery", "global", "search_result")
               for path in ("call", "register", "missing")]
    pages = [Page(school.source_url, "School", "", "", source, date(2026, 12, 23)) for source in sources[:2]]
    rows = discovery_outcomes([s.url for s in sources], set(), sources, pages, [school], [school], [audit], [school])
    assert [row["outcome"] for row in rows] == ["published", "published", "fetch_failed"]
    assert search_metrics(rows) == {"search_published": 1, "search_audited": 1, "search_linked_pages": 0}
    linked = [dict(rows[0], linked_from="https://partner.edu", resolved_url=school.source_url + suffix)
              for suffix in ("?id=1", "?id=1&utm_source=news", "?id=2")]
    assert search_metrics(linked) == {"search_published": 2, "search_audited": 2, "search_linked_pages": 2}


def test_shared_page_reports_one_destination_and_independent_track_decisions():
    day = date(2026, 12, 25)
    with evaluation_date(day):
        general = replace(sample_candidate({}), source_layer="discovery", identity_key="general",
                          start_date=date(2027, 7, 1), end_date=date(2027, 8, 15),
                          deadline=date(2027, 1, 25), discovery_verified=False)
        limited = replace(general, identity_key="limited", start_date=date(2027, 6, 1),
                          discovery_verified=True)
        source = Source("call", "https://uni.edu/apply", "discovery", "global", "search_result")
        page = Page(general.source_url, "School", "", "", source, day)
        audit = {"audit_key": audit_key(limited), "discovery_verified": True}
        records = [general, limited]
        row, = discovery_outcomes([source.url], set(), [source], [page], records, records,
                                  [audit], [limited], enriched=records[::-1])
    assert row["outcome"] == "published" and "start_date" not in row
    tracks = {entry["identity_key"]: entry for entry in row["tracks"]}
    assert tracks["general"]["outcome"] == "not_audited" and not tracks["general"]["audited"]
    assert tracks["limited"]["outcome"] == "published" and tracks["limited"]["audited"]
    capture = {"generated": day.isoformat(), "query_round": 1, "queries": ["q"],
               "results": [{"url": source.url, "query": "q"}], "accepted_urls": [source.url],
               "selected_urls": [source.url], "outcomes": [row]}
    counts = query_metrics(capture, {"q": "family"})["family"]
    assert counts["extracted"] == counts["audited"] == counts["published"] == 1
    gold = {"as_of": day.isoformat(), "programmes": [
        dict(url=page.url, id="one", start="2027-07-01", end="2027-08-15", deadline="2027-01-25"),
    ]}
    hits = evaluate_rotation(gold, [capture])["hits"]
    assert hits["fetched"] == hits["extracted"] == 1 and hits["audited"] == hits["published"] == 0
    gold["programmes"][0]["start"] = "2027-06-01"
    hits = evaluate_rotation(gold, [capture])["hits"]
    assert hits["extracted"] == hits["audited"] == hits["published"] == 1
    # Matching dates alone cannot identify one of two simultaneous tracks.
    tracks["general"]["start_date"] = tracks["limited"]["start_date"]
    hits = evaluate_rotation(gold, [capture])["hits"]
    assert hits["audited"] == hits["published"] == 0
    gold["programmes"][0]["start"] = "2027-05-01"
    hits = evaluate_rotation(gold, [capture])["hits"]
    assert hits["extracted"] == hits["audited"] == hits["published"] == 0


def test_removed_track_keeps_extraction_dates_without_inheriting_sibling_audit():
    day = date(2026, 12, 25)
    with evaluation_date(day):
        raw = replace(sample_candidate({}), source_layer="discovery", identity_key="one")
    other = replace(raw, identity_key="two", start_date=date(2027, 5, 12))
    source = Source("call", raw.source_url, "discovery", "global", "search_result")
    page = Page(raw.source_url, "School", "", "", source, day)
    audit = {"audit_key": audit_key(raw), "gate_publication": True, "issues": [{"field": "fee"}]}
    row, = discovery_outcomes([source.url], set(), [source], [page], [raw, other], [raw], [audit], [])
    tracks = {entry["identity_key"]: entry for entry in row["tracks"]}
    assert tracks["one"]["outcome"] == "audit_rejected" and tracks["one"]["audit_fields"] == ["fee"]
    assert tracks["two"]["outcome"] == "merged_or_removed" and tracks["two"]["start_date"] == "2027-05-12"
    assert not tracks["two"]["ranked"] and not tracks["two"]["audited"] and "audit_fields" not in tracks["two"]
    assert row["audited"] and search_metrics([row])["search_published"] == 0
