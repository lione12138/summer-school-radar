from __future__ import annotations

from datetime import date

from research_school_radar.discovery_filter import aggregator_discovery_leads, filter_discovery_results
from research_school_radar.search import SearchResult


def _result(title: str, url: str, snippet: str = "") -> SearchResult:
    return SearchResult(title=title, url=url, snippet=snippet, query="summer school", provider="serper")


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
             for i, host in enumerate(("leadersoftoday.com", "petersons.com", "pathwaystoscience.org"))]
    day = date(2026, 12, 23)
    assert aggregator_discovery_leads(leads, today=day) == leads
    assert filter_discovery_results(leads, today=day).rejected == {"aggregator_domain": 3}
