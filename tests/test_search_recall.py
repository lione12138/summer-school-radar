from datetime import date
from pathlib import Path

from research_school_radar.discovery_filter import filter_discovery_results
from research_school_radar.empty_source_recovery import grouped_queries
from research_school_radar.search import SearchResult
from research_school_radar.utils import load_yaml
from research_school_radar.search import official_resolution_queries
from research_school_radar.discovery_filter import aggregator_discovery_leads
from research_school_radar.ai_pipeline import _select_top_semantic_pages
from research_school_radar.ai_page_filter import filter_llm_pages
from research_school_radar.semantic import SemanticChunk, useful_semantic_chunk
from research_school_radar.empty_source_recovery import budgeted_pages
from research_school_radar.publication import has_meaningful_title


def test_search_plan_uses_application_cycle_instead_of_outdated_years():
    groups = load_yaml(Path("config/queries.yaml"))["queries"]
    for when in (date(2026, 12, 23), date(2027, 1, 7)):
        for n in (1, 2):
            plan = grouped_queries(groups, today=when, round_number=n, limit=20)
            assert len(set(plan)) == 20
            assert all("2027" in q and "{" not in q for q in plan)


def test_provider_markup_paths_and_named_research_cohorts_are_normalized_before_filtering():
    hits = [SearchResult(title, "https://uni.edu/" + path, snippet, "query") for title, path, snippet in (
        ("Institute", "news/winter-school-2027", "Applications open"),
        ("Apply here", "course", "An exciting Summer <strong>School</strong> for doctoral students"),
        ("Summer Student Research Program", "students", "2027"),
        ("Summer Research Opportunities Program", "srop", "Undergraduate research projects"),
        ("Summer school for high school students", "kids", "2027"),
        ("News", "phd-position", "Application now open"),
        ("Research", "conference/summer-school-2027", "Call for papers"),
        ("Summer School", "study/2024", "2024"),
    )]
    assert filter_discovery_results(hits, today=date(2026, 12, 23)).accepted == hits[:4]


def test_aggregator_leads_search_the_programme_not_the_promotional_headline():
    titles = [
        "Top 10 Best Places to Study in 2027 | study.eu",
        "Example Summer School 2027 in Vienna: Fully Funded 9-Week Programme",
        "Example Summer School 2027 (Fully Funded)",
    ]
    hits = [SearchResult(title, f"https://study.eu/{n}", "Summer school", "test") for n, title in enumerate(titles)]
    leads = aggregator_discovery_leads(hits, today=date(2026, 12, 23))
    assert leads == hits[1:]
    queries = official_resolution_queries(leads)
    assert len(queries) == 1 and "Example Summer School" in queries[0]
    assert "2027" in queries[0] and "Fully Funded" not in queries[0]


def test_primary_programme_page_outranks_its_own_faq_without_starving_other_queries():
    faq = SearchResult("Application FAQs", "https://uni.edu/summer-school/faq", "", "school")
    main = SearchResult("Campus Summer School", "https://uni.edu/summer-school/", "", "school")
    other = SearchResult("Training Course", "https://lab.edu/c", "", "other")
    assert budgeted_pages([faq, main, other], limit=2) == [main, other]


def test_semantic_source_limit_does_not_pool_independent_unknown_organizers():
    items = [SemanticChunk(f"https://{host}.edu/{n}", "Summer Student Research Program 2027",
                           "", 0, "Application deadline and funding", 0.9)
             for n, host in enumerate(("a", "a", "b"))]
    assert _select_top_semantic_pages(items, 5, max_pages_per_source=1) == [items[0], items[2]]
    assert useful_semantic_chunk(items[0].text, items[0].page_title)
    assert filter_llm_pages(items, [], today=date(2026, 12, 23)).chunks == items


def test_proposal_call_is_not_a_student_application():
    assert not has_meaningful_title("Call for Proposals")
    assert not has_meaningful_title("Call for Summer School Proposals 2027")
    assert has_meaningful_title("Call for Applications: Geology Summer School")
