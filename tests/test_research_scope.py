"""Seasonal research names should reach extraction without bypassing cohort gates."""
from datetime import date

import pytest

from research_school_radar.discovery_filter import filter_discovery_results
from research_school_radar.extract import extract_candidate
from research_school_radar.models import Page, Source
from research_school_radar.parse import candidate_links, has_programme_signal
from research_school_radar.programme_scope import is_summer_research, research_cohort_evidence
from research_school_radar.run_date import evaluation_date
from research_school_radar.search import SearchResult


DAY = date(2026, 12, 24)
URL = "https://example.edu/cohort"
BODY = ("Sample University. Join a research project on campus in London. "
        "June 1–July 31, 2027. Application deadline: February 1, 2027.")


def _page(title, body=BODY):
    source = Source("Sample University", URL, "discovery", "", "search_result")
    return Page(URL, title, f"{title}. {body}", f"<main><h1>{title}</h1>{body}</main>", source, DAY)


@pytest.mark.parametrize("title", [
    "Research Experiences for Undergraduates in Physics",
    "Research Experience for Undergraduates (REU)",
    "NSF REU in Ecology", "Summer REU", "REU Program", "REU Site in Statistics",
    "Summer Undergraduate Research Fellowship (SURF)",
    "Summer Research Fellowships", "Summer Research Studentship",
    "Undergraduate Summer Research", "Undergraduate Summer Research Programme",
])
def test_scoped_research_names_reach_extraction(title):
    hit = SearchResult(title, URL, "", "query")
    assert filter_discovery_results([hit], today=DAY).accepted == [hit]
    assert has_programme_signal(title)
    assert research_cohort_evidence(f"{title}. {BODY}")
    with evaluation_date(DAY):
        candidate = extract_candidate(_page(title), {})
    assert candidate and candidate.type == "summer_research_programme"
    assert not candidate.discovery_verified


@pytest.mark.parametrize("name", [
    "Summer reunion", "Reuse programme", "Preuniversity training",
    "Undergraduate Summer Research Symposium", "Industry internship",
    "Research fellowship", "Summer job", "Undergraduate summer research poster session",
])
def test_generic_events_and_substrings_are_not_research_names(name):
    assert not is_summer_research(name)
    assert not has_programme_signal(name)
    assert filter_discovery_results([SearchResult(name, URL, "", "query")], today=DAY).accepted == []


@pytest.mark.parametrize("body", [
    BODY.replace("research project", "reading group"),
    BODY.replace("Sample University", "Company"),
    BODY.split("Application deadline")[0],
    BODY.replace("June 1–July 31, 2027.", ""),
    BODY + " For high school students.", BODY + " Corporate internship.",
    BODY + " PhD positions.", BODY + " Semester program.",
])
def test_research_name_alone_does_not_establish_a_cohort(body):
    page = _page("Summer Research Fellowship", body)
    assert not research_cohort_evidence(page.text)
    with evaluation_date(DAY):
        assert extract_candidate(page, {}) is None


def test_official_index_follows_acronym_only_in_a_programme_name():
    page = _page("Index", '<a href="/a">Reuse</a><a href="/b">NSF REU in Mathematics</a>')
    assert candidate_links(page) == ["https://example.edu/b"]
