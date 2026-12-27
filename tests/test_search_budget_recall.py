"""Regression cases from bounded search runs, using no live provider calls."""
from datetime import date
from pathlib import Path

import pytest

from research_school_radar.empty_source_recovery import budgeted_pages, grouped_query_plan
from research_school_radar.search import SearchResult
from research_school_radar.utils import load_yaml


DAY = date(2026, 12, 27)


def hit(title, address, query="main"):
    return SearchResult(title, "https://" + address, "Summer School 2027", query)


@pytest.mark.parametrize(("title", "url"), [
    ("Recruitment schedule for 2026/2027 - Doctoral School", "graduate.edu/schedule"),
    ("Terms and conditions of admissions 2026/2027 -- University Doctoral School", "school.edu/terms"),
    ("Doctoral programme in Education and ICT", "graduate.edu/programme"),
    ("Students attend summer school overseas", "university.edu/articles/news/42"),
    ("Law Summer School | Ages 16–18", "college.org/law"),
    ("Symposium Short Courses 2027", "river.org/symposium-short-courses-2027"),
    ("Short Courses | Engineering Symposium", "meeting.edu/workshops"),
])
def test_low_value_search_titles_yield_to_possible_training_pages(title, url):
    background = hit(title, url)
    candidate = hit("Analytical Paleobiology School", "campus.de/science-schools", "biology")
    assert budgeted_pages([background, candidate], today=DAY) == [candidate, background]


def test_short_school_admissions_and_news_calls_remain_eligible_for_priority():
    admissions = hit("Admissions | Education Summer School 2027", "training.edu/apply")
    news_call = hit("Students join Marine Summer School 2027 – apply now", "coast.edu/news/1", "ocean")
    directory = hit("Marine Training", "academy.edu/list")
    assert budgeted_pages([directory, admissions, news_call], today=DAY, limit=2) == [admissions, news_call]


def test_specific_course_beats_its_symposium_directory():
    directory = hit("Symposium Short Courses 2027", "river.org/symposium-short-courses-2027")
    course = hit("Winter 2027 Short Course: River Sediment Dynamics", "river.org/winter-2027-short-course")
    assert budgeted_pages([directory, course], today=DAY, limit=1) == [course]


def test_dedicated_academic_research_application_competes_even_without_a_brand_name():
    overview = hit("Summer Student Research Program", "summerstudents.ucsf.edu/")
    application = hit("How to Apply | Summer Student Research Program", "summerstudents.ucsf.edu/apply")
    other = hit("University news", "other.edu/news")
    assert budgeted_pages([other, overview, application], today=DAY, limit=2) == [overview, application]


def test_subject_and_path_corroborate_two_separate_current_courses_at_an_institute():
    first = hit("Summer School 2027 Field Experiments", "tinbergen.nl/field-experiments")
    second = hit("Summer School 2027 Development Economics", "tinbergen.nl/development-economics")
    third = hit("Summer School 2027 Climate Economics", "tinbergen.nl/climate-economics")
    other = hit("Marine Winter School 2027", "institute.org/ocean", "ocean")
    undated = hit("Quantum Summer School", "physics.edu/school", "quantum")
    ranked = budgeted_pages([first, second, third, undated, other], today=DAY)
    assert ranked == [first, other, second, undated, third]


@pytest.mark.parametrize(("title", "path"), [
    ("Summer School 2027 Development Economics", "news/development-economics"),
    ("Summer School 2027 Development Economics", "unrelated"),
    ("Summer School 2027 Field Experiments", "alternate-field-experiments"),
    ("Summer School 2026 Development Economics", "development-economics"),
])
def test_repost_unmatched_duplicate_and_past_siblings_cannot_jump_the_queue(title, path):
    first = hit("Summer School 2027 Field Experiments", "tinbergen.nl/field-experiments")
    second = hit(title, "tinbergen.nl/" + path)
    undated = hit("Quantum Summer School", "physics.edu/school")
    assert budgeted_pages([first, second, undated], today=DAY, limit=2) == [first, undated]


def test_noisy_regional_and_doctoral_queries_require_a_short_cohort_without_extra_budget():
    groups = load_yaml(Path("config/queries.yaml"))["queries"]
    plan = grouped_query_plan(groups, today=DAY, round_number=7, limit=20)
    focused = [q for q in plan if q.startswith(("site:edu.mo ", "site:edu.ph ", "site:pl "))
               or "research methods" in q]
    assert len(plan) == 20 and len(focused) == 4
    assert all('"summer school 2027"' in query for query in focused)
