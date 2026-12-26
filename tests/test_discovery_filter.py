from __future__ import annotations

from datetime import date

import pytest

from research_school_radar.discovery_filter import (
    aggregator_discovery_leads, filter_discovery_results, redirect_title_queries,
)
from research_school_radar.discovery_input import public_fetch_url
from research_school_radar.search import SearchResult


def _result(title: str, url: str, snippet: str = "") -> SearchResult:
    return SearchResult(title=title, url=url, snippet=snippet, query="summer school", provider="serper")


def test_only_suitable_syndicated_titles_use_the_official_resolution_budget():
    good = _result("Sky Summer Research Programme 2027", "https://researchdecode.com/sky")
    award = _result("Travel Award 2027", "https://researchdecode.com/grants", "For the Sky Summer School")
    title = "Summer Research Programs for <strong>High School</strong> 2027 · Careers"
    secondary = _result(title, "https://researchdecode.com/pupils")
    direct = _result(title, "https://uni.edu/summer-school")
    teacher = _result("Ecology Summer School for High School Teachers 2027", "https://uni.edu/teaching")
    hits = [good, award, secondary, direct, teacher]
    day = date(2026, 12, 26)
    assert filter_discovery_results(hits, today=day).accepted == [teacher]
    assert aggregator_discovery_leads(hits, today=day) == [good]
    wrapper = SearchResult(title, "https://google.com/url?q=1", "", "site:edu summer school")
    assert redirect_title_queries([wrapper], today=day, remaining=1) == []


def test_resolution_can_fetch_specific_academic_application_pages_without_trusting_wrappers():
    query = "Example Summer School 2027 application -site:study.eu"
    url = "https://training.institute.ac.at/how-to-apply/"
    application = SearchResult("How to Apply", url, "", query)
    hits = [
        application, _result("How to Apply", url), SearchResult("How to Apply", url, "", query.replace("2027", "2024")),
        SearchResult("How to Apply", "https://paid.example/how-to-apply/", "", query),
        SearchResult("How to Apply", "https://school.edu/degrees/", "", query),
        SearchResult("How to Apply", url, "PhD positions", query),
        _result("Summer School 2027", "https://www.google.com/goto?url=opaque"),
        _result("Summer School 2027", "https://threads.com/post"),
    ]
    result = filter_discovery_results(hits, today=date(2026, 12, 24))
    assert result.accepted == [application]
    assert result.rejected == {
        "excluded_programme_type": 1, "missing_programme_signal": 4,
        "search_redirect": 1, "social_domain": 1,
    }


def test_jobs_board_never_becomes_direct_evidence_for_a_summer_fellowship():
    hit = _result("Summer Research Fellowship 2027", "https://www.usajobs.gov/job/1234")
    filtered = filter_discovery_results([hit], today=date(2026, 12, 24))
    assert not filtered.accepted
    assert filtered.rejected == {"aggregator_domain": 1}


def test_opaque_redirects_only_supply_named_titles_within_unused_resolution_slots():
    def hit(domain, title):
        return SearchResult(title, "https://www.google.com/goto?url=opaque", "Do not send this",
                            f"site:{domain} training", "serper")

    rows = [
        hit("ac.uk", "Summer School 2027"),
        hit("edu", "International Summer School 23–27 August 2027"),
        hit("fr", "Physics Summer School 2026"),
        hit("nl", "Climate Summer School ..."),
        hit("br", "Ocean Summer School 2027 site:aggregator.org"),
        hit("de", "Public Finance Summer School"),
        hit("de", "Berlin History Summer School 2027"),
        hit("ac.jp", "<b>Tokyo</b> Winter School"),
        hit("org", "Berlin History Summer School 2027"),
        _result("Ignored Winter School 2027", "https://google.com/url?url=opaque"),
    ]
    today = date(2026, 12, 24)
    first = "Berlin History Summer School 2027 application official"
    assert redirect_title_queries(rows, today=today, remaining=0) == []
    assert redirect_title_queries(rows, today=today, remaining=1) == [first]
    assert redirect_title_queries(rows, today=today, remaining=8) == [
        first, "Tokyo Winter School 2027 application official",
        "Public Finance Summer School 2027 application official",
    ]
    assert not filter_discovery_results(rows, today=today).accepted
    with pytest.raises(ValueError, match="lead-only"):
        public_fetch_url(rows[0].url)


def test_discovery_filter_rejects_social_aggregator_non_programme_and_past_results() -> None:
    result = filter_discovery_results(
        [
            _result("Summer School 2027", "https://linkedin.com/posts/example"),
            _result("Summer School 2027", "https://opportunitiescorners.com/example"),
            _result("Climate policy research", "https://nature.com/articles/example"),
            _result("Hydrology Short Course 2025", "https://cwra.org/course"),
            _result("PhD studentships at the School of Energy 2027", "https://ucl.ac.uk/news/phd"),
        ],
        today=date(2026, 7, 14),
    )

    assert result.accepted == []
    assert result.rejected == {
        "aggregator_domain": 1,
        "excluded_programme_type": 1,
        "missing_programme_signal": 1,
        "past_year": 1,
        "social_domain": 1,
    }


def test_discovery_filter_accepts_current_official_or_institutional_programmes() -> None:
    current = _result(
        "APA Seasonal School 2026",
        "https://acts-net.org/apa-seasonal-school-2026",
    )
    academic = _result(
        "Groundwater Short Course",
        "https://ucanr.edu/site/groundwater/short-course",
        "University registration and course dates",
    )

    result = filter_discovery_results([current, current, academic], today=date(2026, 7, 14))

    assert result.accepted == [current, academic]
    assert result.rejected == {"duplicate_url": 1}


def test_discovery_filter_accepts_fall_schools_and_summer_institutes() -> None:
    fall_school = _result("Computational Linguistics Fall School 2026", "https://utn.de/fall-school")
    summer_institute = _result("Qualitative Methods Summer Institute 2027", "https://example.edu/institute")

    result = filter_discovery_results([fall_school, summer_institute], today=date(2026, 8, 3))

    assert result.accepted == [fall_school, summer_institute]


def test_aggregator_results_are_leads_only_and_never_accepted_as_evidence() -> None:
    lead = _result(
        "Empirical Research Methods Summer School 2026",
        "https://www.summerschoolsineurope.eu/course/123",
    )

    assert aggregator_discovery_leads([lead], today=date(2026, 8, 4)) == [lead]
    filtered = filter_discovery_results([lead], today=date(2026, 8, 4))
    assert filtered.accepted == []
    assert filtered.rejected == {"aggregator_domain": 1}


def test_page_slots_are_reserved_for_fetchable_programme_pages():
    def hit(path):
        return _result("University Summer School 2027", "https://example.edu/" + path)

    links = [hit(path) for path in [
        "call.PDF?version=2027", "files/course%2Epdf", "high-school-programs/aid",
        "pre-college-program/cost", "university?content/2964&utm_source=search",
        "university?content/2964", "university?content/2965", "university?content/2965#track-b",
    ]]
    links += [_result("GitHub - AI Summer School list", "https://github.com/user/awesome-ai-summerschool"),
              _result("Summer research programs for undergraduates 2027", "https://opendoors.to/guides/research")]
    filtered = filter_discovery_results(links, today=date(2026, 12, 23))
    assert filtered.accepted == [links[4], links[6], links[7]]
    assert filtered.rejected == {"unsupported_document": 2, "excluded_programme_type": 2,
                                 "aggregate_listing": 2, "duplicate_url": 1}


def test_third_party_programme_directories_supply_titles_only():
    leads = [_result(f"Climate {i} Summer School 2027", f"https://www.{host}/program")
             for i, host in enumerate(("leadersoftoday.com", "petersons.com", "pathwaystoscience.org", "opencallsboard.com"))]
    day = date(2026, 12, 23)
    social = _result("Climate Summer School 2027", "https://bsky.app/profile/climate.edu")
    assert aggregator_discovery_leads(leads + [social], today=day) == leads
    assert filter_discovery_results(leads + [social], today=day).rejected == {"aggregator_domain": 4, "social_domain": 1}
