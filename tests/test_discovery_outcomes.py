from dataclasses import replace
from datetime import date

from research_school_radar.discovery_outcomes import attribute_outcomes, discovery_outcomes, search_metrics
from research_school_radar.extract import sample_candidate
from research_school_radar.models import Page, Source
from research_school_radar.record_audit import audit_key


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
