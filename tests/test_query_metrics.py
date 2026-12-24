from copy import deepcopy

from research_school_radar.query_metrics import query_metrics


def test_queries_share_credit_once_and_empty_queries_count_before_filtering():
    main = "https://uni.edu/summer-school"
    archive = main + "/old"
    capture = {
        "queries": ["research", "regional", "empty", "duplicate"],
        "resolution_queries": ["official"],
        "results": [
            {"query": "research", "url": main + "?utm_source=news", "rejection": "missing_programme_signal"},
            {"query": "research", "url": archive, "rejection": "past_year"},
            {"query": "regional", "url": main + "/"},
            {"query": "duplicate", "url": main},
            {"query": "official", "url": main + "/faq"},
        ],
        "accepted_urls": [main + "/", main + "/faq"],
        "selected_urls": [main],
        "outcomes": [
            {"url": main, "fetched": True, "extracted": True, "audited": True, "outcome": "audit_rejected"},
            {"url": main + "/faq", "fetched": False, "extracted": False, "audited": False, "outcome": "page_budget"},
        ],
    }
    original = deepcopy(capture)
    rows = query_metrics(capture, {"research": "subject", "regional": "country",
                                  "duplicate": "subject", "empty": "country"})
    assert rows["country"] == {
        "queries": 2, "empty_queries": 1, "results": 1, "accepted": 1, "selected": 1,
        "fetched": 1, "extracted": 1, "audited": 1, "published": 0,
    }
    assert rows["subject"]["empty_queries"] == 0
    assert rows["subject"]["results"] == 1 and rows["subject"]["accepted"] == 0
    assert rows["resolution"]["accepted"] == 1 and rows["resolution"]["selected"] == 0
    assert capture == original


def test_partner_links_follow_redirects_and_deduplicate_across_families_without_rechecks():
    partner, final = "https://partner.edu/news", "https://partner.edu/current"
    alias = "https://mirror.edu/alias"
    school = "https://uni.edu/school?id=7"
    prior = "https://uni.edu/school?id=9"
    published = {"fetched": True, "extracted": True, "audited": True, "outcome": "published"}
    capture = {
        "queries": ["q", "other"],
        "results": [{"url": partner, "query": "q"}, {"url": alias, "query": "other"}],
        "accepted_urls": [partner, alias],
        "selected_urls": [partner, alias],
        "outcomes": [
            dict(published, url=school, linked_from=final),
            {"url": partner, "resolved_url": final, "fetched": True, "extracted": False,
             "audited": False, "outcome": "no_extraction"},
            {"url": alias, "resolved_url": final, "fetched": True, "outcome": "no_extraction"},
            dict(published, url=school + "&utm_campaign=spring", linked_from=final),
            {"url": "https://uni.edu/faq", "linked_from": partner, "fetched": True,
             "extracted": False, "audited": False, "outcome": "no_extraction"},
            dict(published, url=prior, linked_from="https://unrelated.edu"),
        ],
        "rechecks": [dict(published, url=prior)],
    }
    rows = query_metrics(capture, {"q": "subject", "other": "country"})
    assert rows["subject"]["selected"] == 1 and rows["subject"]["fetched"] == 3
    assert rows["subject"]["extracted"] == rows["subject"]["published"] == 1
    assert rows["country"]["fetched"] == rows["country"]["published"] == 0


def test_stage_absence_is_distinct_from_zero_and_opaque_routes_stay_separate():
    families = {"x": "country"}
    capture = {"queries": ["x"]}
    missing = query_metrics(capture, families)["country"]
    assert missing["queries"] == 1
    assert all(count is None for stage, count in missing.items() if stage != "queries")
    orphan = query_metrics(dict(capture, accepted_urls=["https://uni.edu/"], outcomes=[]), families)["country"]
    assert orphan["accepted"] is orphan["published"] is None
    empty = query_metrics(dict(capture, results=[], accepted_urls=[], outcomes=[]), families)["country"]
    assert empty["empty_queries"] == 1 and empty["results"] == empty["published"] == 0
    assert empty["selected"] is None
    urls = ["https://uni.edu/?school/1", "https://uni.edu/?school/2"]
    capture.update(results=[{"query": "x", "url": u} for u in urls], accepted_urls=urls,
                   outcomes=[{"url": urls[0], "fetched": True}])
    earlier = query_metrics(capture, families)["country"]
    assert earlier["results"] == earlier["accepted"] == 2
    assert earlier["fetched"] == 1 and earlier["selected"] is None
    assert earlier["extracted"] is earlier["audited"] is earlier["published"] is None
