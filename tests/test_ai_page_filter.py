from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.ai_page_filter import earliest_rejection, filter_llm_pages
from research_school_radar.models import Candidate, Page, Source
from research_school_radar.retrieval_language import has_programme_signal
from research_school_radar.semantic import SemanticChunk


def _chunk(url: str, title: str, text: str, score: float = 0.8) -> SemanticChunk:
    return SemanticChunk(url, title, "source", 0, text, score)


def _candidate(url: str, *, deadline: date | None = None) -> Candidate:
    return Candidate(
        title="Example Summer School",
        type="summer school",
        organizer="Example University",
        source_layer="1",
        region_priority="global",
        location="Example City",
        mode="in-person",
        start_date=date(2027, 7, 1),
        end_date=date(2027, 7, 7),
        duration_days=7,
        deadline=deadline,
        deadline_status="open",
        funding_available=True,
        funding_type=["scholarship"],
        funding_evidence="Scholarships available",
        topic_keywords=["climate"],
        eligibility="PhD students",
        target_level="doctoral",
        fee="EUR 300",
        fee_eur=300,
        application_link="",
        source_url=url,
        summary="Research training",
        recommendation_reason="Relevant",
        risk_points="",
    )


def test_llm_page_filter_rejects_listing_past_and_weak_pages() -> None:
    chunks = [
        _chunk("https://example.org/summer-schools", "Summer Schools", "Application deadline and fees"),
        _chunk("https://example.org/school-2025", "Hydrology Summer School 2025", "Applications are open"),
        _chunk("https://example.org/about", "Example Institute", "Applications and funding"),
        _chunk("https://example.org/course", "Hydrology Short Course", "General overview only"),
    ]

    result = filter_llm_pages(chunks, [], today=date(2026, 7, 14))

    assert result.chunks == []
    assert result.stats["rejected"] == {
        "listing_or_generic_page": 2,
        "past_explicit_year": 1,
        "weak_detail_signal": 1,
    }


def test_llm_page_filter_keeps_current_detailed_programme_and_rejects_past_candidate() -> None:
    current_url = "https://example.org/summer-school-2027"
    past_url = "https://example.org/winter-school"
    chunks = [
        _chunk(current_url, "Hydrology Summer School 2027", "Applications are open. Fee EUR 300."),
        _chunk(past_url, "Climate Winter School", "Registration and funding information."),
    ]
    candidates = [
        _candidate(current_url, deadline=date(2027, 5, 1)),
        _candidate(past_url, deadline=date(2026, 5, 1)),
    ]

    result = filter_llm_pages(chunks, candidates, today=date(2026, 7, 14))

    assert [chunk.page_url for chunk in result.chunks] == [current_url]
    assert result.stats["rejected"] == {"past_candidate": 1}


def test_llm_page_filter_keeps_detailed_fall_school() -> None:
    url = "https://example.edu/fall-school-2027"
    chunks = [_chunk(url, "Linguistics Fall School 2027", "Applications are open. Fee EUR 150.")]

    result = filter_llm_pages(chunks, [], today=date(2026, 8, 3))

    assert [chunk.page_url for chunk in result.chunks] == [url]


DAY = date(2026, 12, 24)


def _page(chunk: SemanticChunk) -> Page:
    source = Source("Institute", chunk.page_url, "1", "", "university")
    return Page(chunk.page_url, chunk.page_title, chunk.text, "", source, DAY)


@pytest.mark.parametrize("path,title,body", [
    ("/news/2026/12/call-for-applications-polar-winter-school-2027/",
     "Call for Applications: Polar Winter School 2027",
     "Students are invited to apply for the fourth Polar Winter School on 8–14 March 2027."),
    ("/events/2739-2027-phd-school", "2027 PhD School - IMISCOE",
     "The application deadline is 15 November 2026."),
    ("/events/winter-school", "Climate Winter School - Example University",
     "Applications are open. Registration fee: EUR 50."),
    ("/news/2025/12/river", "River Summer School 2027", "Apply by 30 December 2026."),
    ("/study/schools/river", "River Summer School - Example University", "Apply now."),
])
def test_specific_programme_not_rejected_by_collection_prefix_or_university_suffix(path, title, body):
    chunk = _chunk("https://example.edu" + path, title, body)
    when = date(2026, 10, 22)
    assert not earliest_rejection(_page(chunk), [], today=when)
    assert filter_llm_pages([chunk], [], today=when).chunks == [chunk]


@pytest.mark.parametrize("path,title", [
    ("/news", "News"), ("/news/2026/12/", "December announcements"),
    ("/events/", "Upcoming events"), ("/events/page/2", "Calendar of events"),
    ("/events/summer-schools", "Summer Schools"), ("/events/summer-school-list", "Summer School Calendar"),
    ("/events/workshop", "Workshop schedule"), ("/news/2026/12/article", "Funding news"),
    ("/archive/seasons", "Polar Winter School 2027"), ("/staff/post", "Training School 2027"),
])
def test_event_listing_or_generic_article_remains_rejected(path, title):
    chunk = _chunk("https://example.edu" + path, title,
                   "Polar Winter School 2027. Apply by 1 January 2027. More events: River Summer School.")
    result = filter_llm_pages([chunk], [], today=DAY)
    assert not result.chunks and result.stats["rejected"] == {"listing_or_generic_page": 1}


def test_named_event_without_evidence_and_generic_pages_without_training_remain_rejected():
    chunks = [
        _chunk("https://example.edu/events/river", "River Summer School 2027", "Meet the participants."),
        _chunk("https://example.edu/call", "Research opportunity", "Application deadline: 15 March 2027."),
        _chunk("https://example.edu/news/annual", "Summer School 2027", "Read more about our annual gathering."),
    ]
    assert not filter_llm_pages(chunks, [], today=DAY).chunks


def test_unrelated_dates_templates_and_virtual_only_announcements_do_not_gain_slots():
    chunks = [
        _chunk("https://example.edu/office", "Bureau elections",
               "Home · Summer School · Staff · Contact. Deadline for nominations: 1 January 2027."),
        _chunk("https://example.edu/resources/templates/application", "Summer School Application Form",
               "Application form. Staff directory. Useful links."),
        _chunk("https://example.edu/events/virtual", "Virtual Summer School 2027",
               "Registration fee: EUR 30. Live subtitles are available."),
    ]
    assert not filter_llm_pages(chunks, [], today=DAY).chunks
    hybrid = replace(chunks[-1], text="Apply now. In-person participation is also possible.")
    assert filter_llm_pages([hybrid], [], today=DAY).chunks == [hybrid]


@pytest.mark.parametrize("title,body", [
    ("2027年应用数学暑期学校", "申请截止日期为2027年1月15日。"),
    ("2027年度サマースクール", "応募締切：2027年1月15日。"),
    ("École d’été de mathématiques 2027", "Date limite de candidature : 15 janvier 2027."),
    ("Sommerschule Biologie 2027", "Bewerbungsfrist: 15. Januar 2027."),
    ("Escuela de verano de física 2027", "Fecha límite: 15 de enero de 2027."),
])
def test_multilingual_concrete_facts_reach_extraction(title, body):
    chunk = _chunk("https://example.edu/events/training", title, body)
    assert not earliest_rejection(_page(chunk), [], today=DAY)
    assert filter_llm_pages([chunk], [], today=DAY).chunks == [chunk]


@pytest.mark.parametrize("name", [
    "Summer Undergraduate Research Program", "Research Experiences for Undergraduates",
    "2027年夏季学校", "2027년 여름학교", "Escuela de invierno", "École d'hiver",
    "Sommerschule", "Escola de verão", "Zomerschool", "Летняя школа", "Scuola estiva",
])
def test_training_vocabulary_is_multilingual(name):
    assert has_programme_signal(name)


def test_early_filter_rejects_only_clear_listings_and_expired_calls_before_top_k():
    old = _chunk("https://example.edu/school", "Summer School 2025", "Apply by 1 January 2025.")
    assert earliest_rejection(_page(old), [], today=DAY) == "past_explicit_year"
    assert earliest_rejection(_page(replace(old, page_title="2025年夏季学校")), [], today=DAY) == "past_explicit_year"
    index = _chunk("https://example.edu/events/", "Events", "Summer School. Applications are open.")
    assert earliest_rejection(_page(index), [], today=DAY) == "listing_or_generic_page"
    mixed = replace(old, text="Archive of the 2025 school. Applications for the 2027 school are open.")
    assert not earliest_rejection(_page(mixed), [], today=DAY)
    current = _chunk("https://example.edu/events/2027-phd-school", "2027 PhD School", "Application deadline.")
    closed = _candidate(current.page_url, deadline=date(2026, 11, 15))
    assert earliest_rejection(_page(current), [closed], today=DAY) == "past_candidate"
    assert not filter_llm_pages([current], [closed], today=DAY).chunks
    active = _candidate(current.page_url, deadline=DAY)
    for rows in ([closed, active], [replace(closed, source_url="https://another.edu")]):
        assert not earliest_rejection(_page(current), rows, today=DAY)
    next_call = replace(current, page_title="2028 PhD School", text="Apply by 1 November 2027.")
    assert not earliest_rejection(_page(next_call), [closed], today=DAY)
    assert not earliest_rejection(_page(replace(current, text="Posted in 2025.")), [], today=DAY)
    assert not earliest_rejection(_page(replace(current, page_title="Overview", text="2025 announcement")), [],
                                  today=DAY)
