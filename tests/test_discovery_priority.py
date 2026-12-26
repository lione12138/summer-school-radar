from datetime import date

import pytest

from research_school_radar.discovery_filter import filter_discovery_results
from research_school_radar.empty_source_recovery import budgeted_pages
from research_school_radar.programme_scope import is_summer_research
from research_school_radar.search import SearchResult


DAY = date(2026, 12, 25)


def hit(title, address, query="school"):
    return SearchResult(title, "https://" + address, "", query)


def test_named_application_can_follow_its_own_landing_page_before_a_snippet_only_hit():
    home = hit("Ralph Bunche Summer Institute (RBSI)", "www.apsanet.org/rbsi")
    apply = hit("APSA Ralph Bunche Summer Institute Application Process",
                "apsanet.org/diversity/ralph-bunche-summer-institute/how-to-apply/", "resolution")
    news = hit("News", "news.edu/news", "news")
    other = hit("Archaeology Field School", "uni.edu/field-school", "late")
    hits = [home, news, apply, other]
    assert budgeted_pages(hits, today=DAY, limit=3) == [home, other, apply]
    assert budgeted_pages(hits, today=DAY) == [home, other, apply, news]


def test_priority_is_limited_to_two_extra_hosts_and_one_extra_page_per_host():
    homes = [hit("Climate Summer School", f"h{i}.edu/school", str(i)) for i in range(4)]
    calls = [hit("Climate Summer School Applications", f"h{i}.edu/apply", str(i)) for i in range(4)]
    another = hit("Climate Summer School Registration", "h0.edu/register", "second")
    news = hit("University news", "campus.edu/news", "news")
    hits = homes + calls + [another, news]
    selected = budgeted_pages(hits, today=DAY)
    # "second" competes in the first pass of query interleaving, before
    # another h0 application appears in the second pass.
    assert selected[:7] == [*homes, another, calls[1], news]
    assert len(selected) == len(hits) == len({page.url for page in selected})


@pytest.mark.parametrize(("title", "path"), [
    ("Climate Summer School Application 2026", "apply"),
    ("FAQ | Climate Summer School 2027", "faq"),
    ("Summer School 2027", "apply"),
    ("Summer School Registration", "registration"),
    ("Climate Summer School 2027", "about-the-partners"),
    ("Graduate Admissions", "apply"),
])
def test_weak_repeated_results_wait_for_new_hosts(title, path):
    home = hit("Climate Summer School 2027", "uni.edu/school")
    secondary = hit(title, "uni.edu/" + path, "other")
    news = hit("News", "news.edu/news", "news")
    assert budgeted_pages([home, secondary, news], today=DAY, limit=2) == [home, news]


def test_distinct_named_current_academic_call_is_prioritized_over_news():
    home = hit("Climate Summer School 2027", "uni.edu/climate")
    second = hit("Photonics Winter School 2027", "uni.edu/photonics", "other")
    news = hit("News", "news.edu/news", "news")
    assert budgeted_pages([home, news, second], today=DAY, limit=2) == [home, second]


def test_job_and_degree_pages_with_only_snippet_matches_yield_to_generic_school_news():
    hits = [hit("Now Hiring: Application Reviewers", "jobs.edu/article"),
            hit("Political Science Ph.D. Program", "graduate.edu/degree")]
    news = hit("University news", "news.edu/news", "news")
    assert budgeted_pages([*hits, news], today=DAY) == [news, *hits]


def test_research_opportunity_program_matches_both_spellings_without_a_snippet():
    news = hit("University news", "news.edu/news", "news")
    for title in ("Summer Research Opportunity Program", "Summer Research Opportunities Programme"):
        programme = hit(title, "www.purdue.edu/srop")
        assert is_summer_research(title)
        assert filter_discovery_results([programme], today=DAY).accepted == [programme]
        assert budgeted_pages([news, programme], today=DAY, limit=1) == [programme]
    assert not is_summer_research("Summer Research Opportunities")


def test_edition_and_application_titles_take_precedence_across_queries():
    generic = hit("Summer School 2027", "first.edu/school")
    undated = hit("Climate Winter School", "second.edu/climate")
    call = hit("Apply - Digital IDEAS 2027 | University", "third.edu/ideas", "late")
    dated = hit("Oceans Winter School 2027", "school.example.org/oceans", "fourth")
    official = hit("Climate Winter School 2027", "faculty.ac.uk/course", "last")
    assert budgeted_pages([generic, undated, call, dated, official], today=DAY, limit=3) == [
        call, official, dated,
    ]


def test_url_year_requires_a_programme_and_ignores_news_dates_and_queries():
    rows = [
        hit("Climate Winter School", "first.edu/2027/01/11/climate"),
        hit("Climate Winter School", "second.edu/press?year=2027"),
        hit("Climate Winter School", "third.edu/news/2027/press"),
        hit("Climate Winter School 2026", "fourth.edu/winter-school-2027"),
        hit("Climate Winter School 2027", "last.edu/winter-school-2026", "last"),
        hit("Polar Winter School", "polar.edu/winter-school-2027/apply", "polar"),
        hit("Summer Research Fellowship", "science.ac.in/fellowship2027/index.html", "science"),
    ]
    assert budgeted_pages(rows, today=DAY, limit=3) == rows[-3:]


def test_applications_are_not_advanced_based_on_a_query_or_an_old_call():
    cases = [
        hit("Climate Summer School 2026 - Call for Applications", "first.edu/2027/"),
        hit("Application", "second.edu/call", "Climate Summer School 2027"),
        hit("Now Hiring: 2027 Application Reviewers", "another.edu/jobs"),
        hit("Summer School 2027 - Call for proposals", "grants.edu/apply"),
        hit("Climate Summer School Info Session 2027", "updates.edu/briefing"),
    ]
    live = hit("Winter School 2027 - Call for Applications", "institute.de/winter", "late")
    assert budgeted_pages([*cases, live], today=DAY, limit=1) == [live]


def test_lower_tier_gives_the_next_slot_to_a_query_that_has_not_been_served():
    early = hit("Climate Summer School 2027", "campus.edu/first")
    extra = hit("Climate Summer School", "other.edu/second")
    late = hit("Methods Winter School", "training.edu/methods", "other")
    assert budgeted_pages([early, extra, late], today=DAY, limit=2) == [early, late]


def test_dated_syndicated_title_cannot_preempt_a_direct_call_or_disappear():
    repost = hit("Physics Summer School 2027 - Apply Now", "listing.com/opportunity/physics")
    direct = hit("Physics Summer School", "physics.edu/training", "late")
    past = hit("Physics Summer School 2026", "prior.edu/course")
    assert budgeted_pages([repost, past, direct], today=DAY) == [direct, repost, past]


@pytest.mark.parametrize("suffix", [
    "Apply by 8 December 2026", "Applications close December 24, 2026",
    "Application deadline: 2026-12-24", "Call for Faculty Projects",
    "Applications closed", "Applications are now closed", "Call for Faculty Projects for SURP 2027",
])
def test_closed_and_staff_calls_yield_the_last_slot_but_remain_available(suffix):
    deferred = hit("VISTA Spring School 2027 – " + suffix, "vista.edu/school")
    other = hit("Methods Spring School", "new.edu/course", "later")
    assert budgeted_pages([deferred, other], today=DAY) == [other, deferred]


@pytest.mark.parametrize("suffix", [
    "Apply by December 25, 2026", "Apply by December 28, 2026",
    "Apply by 1 December", "Application deadline: 10/11/2026",
    "Early application deadline: 8 December 2026", "Applications closed – reopened",
    "Apply by 8 December 2026 or 15 January 2027", "Apply by 31 November 2026",
    "Fee waiver application deadline: 8 December 2026", "Scholarship applications closed",
])
def test_unresolved_or_partial_deadlines_do_not_demote_a_named_call(suffix):
    strong = SearchResult("VISTA Spring School 2027 – " + suffix, "https://vista.edu/school",
                          "Apply by 8 December 2026", "first")
    other = hit("Methods Spring School", "new.edu/course", "later")
    assert budgeted_pages([strong, other], today=DAY) == [strong, other]
