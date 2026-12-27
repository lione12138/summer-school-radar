from __future__ import annotations

from datetime import date
from pathlib import Path

from research_school_radar.ai_followup import (
    FollowUpCollection,
    FollowUpConfig,
    build_follow_up_chunks,
    collect_follow_up_pages,
    follow_up_links,
    merge_follow_up_items,
    needs_follow_up,
)
from research_school_radar.ai_pipeline import _load_follow_up_config
from research_school_radar.models import Page, Source
from research_school_radar.search import SearchResult
from research_school_radar.semantic import SemanticChunk


def _source(url: str = "https://school.example.org/2027/") -> Source:
    return Source(
        name="Example School",
        url=url,
        layer="1",
        region="Europe",
        source_type="official",
    )


def _page(url: str, html: str, text: str = "Example Summer School application information") -> Page:
    return Page(
        url=url,
        title="Example Summer School 2027",
        text=text,
        html=html,
        source=_source(url),
        fetched_at=date(2026, 6, 27),
    )


def _item(url: str = "https://school.example.org/2027/") -> dict:
    unknown = {"value": "unknown", "evidence_ids": [], "resolved_evidence_texts": []}
    return {
        "page_url": url,
        "page_title": "Example Summer School 2027",
        "validation_warnings": [],
        "llm_extraction": {
            "title": {"value": "Example Summer School 2027", "evidence_ids": ["E1"]},
            "application_deadline": dict(unknown),
            "fee": dict(unknown),
            "funding": dict(unknown),
            "application_url": dict(unknown),
            "start_date": dict(unknown),
            "end_date": dict(unknown),
            "location": dict(unknown),
        },
    }


def test_follow_up_links_prioritize_relevant_same_domain_pages() -> None:
    page = _page(
        "https://school.example.org/2027/",
        """
        <a href="fees.html">Course fees and rates</a>
        <a href="apply.html">Registration and application deadline</a>
        <a href="https://unrelated.example.com/apply">Apply elsewhere</a>
        <a href="news.html">News</a>
        """,
    )

    links = follow_up_links(page, ["application_deadline", "fee"], limit=4)

    assert links[:2] == [
        "https://school.example.org/2027/apply.html",
        "https://school.example.org/2027/fees.html",
    ]
    assert all("unrelated.example.com" not in link for link in links)


def test_collect_follow_up_pages_respects_page_budget_without_network() -> None:
    base = _page(
        "https://school.example.org/2027/",
        '<a href="fees.html">Fees</a><a href="apply.html">Apply and registration deadline</a>',
    )

    def fetcher(source: Source) -> Page:
        return _page(source.url, "", f"Summer school registration fee and deadline at {source.url}")

    result = collect_follow_up_pages(
        [_item()],
        [base],
        FollowUpConfig(
            max_rounds=1,
            max_opportunities=1,
            max_pages_per_opportunity=1,
            max_total_followup_pages=1,
            external_search_enabled=False,
        ),
        max_workers=1,
        fetcher=fetcher,
    )

    assert result.fetched_page_count == 1
    assert len(result.pages_by_parent[base.url]) == 1


def test_known_application_portal_is_fetched_across_official_subdomains() -> None:
    parent = "https://events.example.org/2027/school"
    base = _page(parent, '<a href="https://apply.example.org/form/7">Find out more</a>')
    item = _item(parent)
    item["llm_extraction"]["application_url"] = {
        "value": "https://apply.example.org/form/7",
        "evidence_ids": ["E1"],
    }

    def fetcher(source: Source) -> Page:
        return _page(source.url, "", "Applications are not yet open.")

    result = collect_follow_up_pages(
        [item],
        [base],
        FollowUpConfig(
            max_rounds=1,
            max_opportunities=1,
            max_pages_per_opportunity=1,
            max_total_followup_pages=1,
            external_search_enabled=False,
        ),
        max_workers=1,
        fetcher=fetcher,
    )

    assert [page.url for page in result.pages_by_parent[parent]] == ["https://apply.example.org/form/7"]


def test_controlled_search_keeps_results_on_official_domain() -> None:
    base = _page("https://school.example.org/2027/", "")

    def searcher(queries: list[str], max_results: int):
        assert max_results == 3
        return (
            [
                SearchResult("Fees", "https://school.example.org/2027/fees", "", queries[0]),
                SearchResult("Copy", "https://other.example.net/fees", "", queries[0]),
            ],
            [],
        )

    def fetcher(source: Source) -> Page:
        return _page(source.url, "", "Summer school fee EUR 300")

    result = collect_follow_up_pages(
        [_item()],
        [base],
        FollowUpConfig(max_rounds=0, max_opportunities=1, max_pages_per_opportunity=2),
        max_workers=1,
        fetcher=fetcher,
        searcher=searcher,
    )

    urls = [page.url for page in result.pages_by_parent[base.url]]
    assert urls == ["https://school.example.org/2027/fees"]
    assert result.search_queries


def test_unavailable_registry_page_is_not_fetched_via_ai_links_portal_or_search() -> None:
    parent = "https://school.example.org/2027/"
    blocked = parent + "apply"
    item = _item(parent)
    item["llm_extraction"]["application_url"] = {"value": blocked, "evidence_ids": ["E1"]}
    base = _page(parent, '<a href="apply/">Apply by deadline</a><a href="fees">Fees</a>')

    def search(queries, _count):
        return [SearchResult("Portal", blocked + "?utm_source=search", "", queries[0])], []

    result = collect_follow_up_pages(
        [item], [base], FollowUpConfig(max_rounds=1, max_pages_per_opportunity=2), max_workers=1,
        fetcher=lambda source: _page(source.url, ""), searcher=search, unavailable={blocked},
    )
    assert result.search_queries
    assert [page.url for page in result.pages_by_parent[parent]] == [parent + "fees"]


def test_follow_up_chunks_preserve_parent_and_source_page() -> None:
    parent = "https://school.example.org/2027/"
    related = _page("https://school.example.org/2027/fees", "")
    collection = FollowUpCollection(pages_by_parent={parent: [related]})
    initial = [SemanticChunk(parent, "School", "Example", 0, "Summer school applications", 0.8)]
    follow_up = [SemanticChunk(related.url, "Fees", "Example", 0, "Fee: EUR 300", 0.9)]

    chunks = build_follow_up_chunks(initial, follow_up, collection, max_followup_chunks_per_opportunity=2)

    assert {chunk.page_url for chunk in chunks} == {parent}
    assert any(f"Official source page: {related.url}" in chunk.text for chunk in chunks)


def test_revised_item_only_replaces_equal_or_better_extraction() -> None:
    original = _item()
    original["llm_extraction"]["fee"] = {"value": "EUR 300", "evidence_ids": ["E1"]}
    revised = _item()
    collection = FollowUpCollection(
        pages_by_parent={original["page_url"]: [_page("https://school.example.org/2027/fees", "")]},
        missing_fields_by_parent={original["page_url"]: ["application_deadline"]},
    )

    merged = merge_follow_up_items([original], [revised], collection)

    assert merged[0]["llm_extraction"]["fee"]["value"] == "EUR 300"
    assert merged[0]["follow_up"]["re_extracted"] is False


def test_closed_or_index_items_do_not_trigger_follow_up() -> None:
    closed = _item()
    closed["validation_warnings"] = ["deadline_past"]
    index = _item()
    index["validation_warnings"] = ["index_or_listing_page"]

    assert needs_follow_up(closed) is False
    assert needs_follow_up(index) is False


def test_failed_initial_llm_item_does_not_trigger_more_requests() -> None:
    failed = _item()
    failed["validation_warnings"] = ["llm_unavailable:timeout"]

    assert needs_follow_up(failed) is False


def _school(number: int) -> dict:
    item = _item(f"https://school.example.org/school-{number}/")
    item["llm_extraction"]["title"]["value"] = f"Summer School {number}"
    return item


def test_global_search_budget_gives_each_parent_one_turn_before_second_queries():
    items = [_school(n) for n in range(6)]
    sent = []

    def search(queries, depth):
        sent.extend(queries)
        return [], []

    result = collect_follow_up_pages(
        items, [_page(i["page_url"], "") for i in items], FollowUpConfig(max_rounds=0), searcher=search,
    )
    assert result.search_queries == sent
    assert [query.split('"')[1] for query in sent] == [f"Summer School {n}" for n in (0, 1, 2, 3, 4, 5, 0, 1)]
    assert result.search_queries_considered == 12
    assert result.search_skipped_budget == 4 and not result.search_skipped_capacity


def test_missing_parent_and_full_direct_links_do_not_consume_search():
    missing, full, free = [_school(n) for n in range(3)]
    full["llm_extraction"]["application_url"]["value"] = full["page_url"] + "portal"
    pages = [_page(full["page_url"], '<a href="fees">Fees</a>'), _page(free["page_url"], "")]
    fetched, sent = [], []

    def search(queries, depth):
        sent.extend(queries)
        return [SearchResult("", free["page_url"] + str(i), "", queries[0]) for i in range(depth)], []

    def fetch(source):
        fetched.append(source.url)
        return _page(source.url, "", "Extra information")

    result = collect_follow_up_pages(
        [missing, full, free], pages, FollowUpConfig(max_pages_per_opportunity=1, max_opportunities=2),
        max_workers=1, fetcher=fetch, searcher=search,
    )
    assert result.missing_parent_pages == 1
    assert fetched == [full["page_url"] + "portal", free["page_url"] + "0"]
    assert len(sent) == 1 and '"Summer School 2"' in sent[0]
    assert result.search_queries_considered == 4 and result.search_skipped_capacity == 3
    assert result.page_attempts == result.fetched_page_count == 2


def test_failed_direct_requests_count_toward_shared_budget_across_parents():
    items = [_school(n) for n in range(4)]
    pages = [_page(i["page_url"], '<a href="fees">Fees</a>') for i in items]
    for item in items:
        item["llm_extraction"]["application_url"]["value"] = item["page_url"] + "apply"
    attempts, searches = [], []

    def fetch(source):
        attempts.append(source.url)
        raise TimeoutError

    def search(queries, depth):
        searches.extend(queries)
        return [], []

    result = collect_follow_up_pages(
        items, pages, FollowUpConfig(max_total_followup_pages=2),
        max_workers=1, fetcher=fetch, searcher=search,
    )
    assert len(attempts) == result.page_attempts == 2 and not result.fetched_page_count
    assert not searches and result.search_queries_considered == result.search_skipped_capacity == 8


def test_shared_page_budget_limits_queries_and_interleaves_search_results():
    items = [_school(n) for n in range(3)]
    pages = [_page(i["page_url"], "") for i in items]
    sent = []

    def search(queries, depth):
        sent.extend(queries)
        return [SearchResult("", items[i]["page_url"] + str(rank), "", query)
                for i, query in enumerate(queries) for rank in range(depth)], []

    result = collect_follow_up_pages(
        items, pages, FollowUpConfig(max_total_followup_pages=2), searcher=search,
        fetcher=lambda source: _page(source.url, ""),
    )
    assert len(sent) == result.page_attempts == 2
    assert result.search_skipped_capacity == 4
    assert [page.url for page in result.pages] == [i["page_url"] + "0" for i in items[:2]]


def test_same_query_for_different_editions_has_no_single_parent():
    items = [_item("https://school.example.org/2026/"), _item()]
    result = collect_follow_up_pages(
        items, [_page(i["page_url"], "") for i in items], FollowUpConfig(), searcher=lambda *_: ([], []),
    )
    assert not result.search_queries and result.search_queries_considered == result.search_skipped_ambiguous == 2


def test_shared_search_results_and_redirects_do_not_cross_records():
    first, second = [_school(n) for n in range(2)]
    shared = "https://school.example.org/apply"
    attempts = []

    def search(queries, depth):
        return [
            SearchResult("", shared, "", queries[0]),
            SearchResult("", shared + "/?utm_source=board", "", queries[1]),
            SearchResult("", second["page_url"], "", queries[0]),
            SearchResult("", first["page_url"] + "redirect", "", queries[0]),
            SearchResult("", second["page_url"] + "fees", "", queries[1]),
        ], []

    def fetch(source):
        attempts.append(source.url)
        return _page(second["page_url"] if source.url.endswith("redirect") else source.url, "")

    result = collect_follow_up_pages(
        [first, second], [_page(i["page_url"], "") for i in (first, second)],
        FollowUpConfig(max_queries_per_opportunity=1), searcher=search, fetcher=fetch, max_workers=1,
    )
    assert len(attempts) == 2
    assert first["page_url"] not in result.pages_by_parent
    assert [p.url for p in result.pages] == [second["page_url"] + "fees"]


def test_zero_search_budget_keeps_direct_follow_up(tmp_path: Path):
    config_file = tmp_path / "ai.yaml"
    assert _load_follow_up_config(config_file).max_total_search_queries == 8
    config_file.write_text("follow_up:\n  max_total_search_queries: 0\n", encoding="utf-8")
    item = _school(1)
    result = collect_follow_up_pages(
        [item], [_page(item["page_url"], '<a href="fees">Fees</a>')], _load_follow_up_config(config_file),
        fetcher=lambda source: _page(source.url, "", "More details"), searcher=lambda *_: ([], []),
    )
    assert result.fetched_page_count == 1 and not result.search_queries
    assert result.search_skipped_budget == result.search_queries_considered == 2


def test_an_unavailable_parent_cannot_receive_search_evidence():
    first, other = [_school(n) for n in range(2)]
    stale = _page(first["page_url"], "")
    stale.stale_if_error = True
    result = collect_follow_up_pages(
        [first, other], [stale, _page(other["page_url"], "")], FollowUpConfig(max_opportunities=1),
        fetcher=lambda source: _page(source.url, "", "Unrelated school"),
        searcher=lambda queries, _: ([SearchResult("", first["page_url"], "", queries[0])], []),
    )
    assert result.missing_parent_pages == 1
    assert result.search_queries and all('"Summer School 1"' in q for q in result.search_queries)
    assert not result.page_attempts and not result.pages_by_parent
