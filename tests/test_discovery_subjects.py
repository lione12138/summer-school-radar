"""Classify the current announcement without reading disciplines from adjacent content."""
from datetime import date
from pathlib import Path

import pytest

from research_school_radar.discovery_content import discovery_overrides, prepare_discovery_page
from research_school_radar.eligibility import programme_audience
from research_school_radar.extract import extract_candidate
from research_school_radar.localization import topic_zh
from research_school_radar.models import Page, Source
from research_school_radar.utils import load_yaml


DAY = date(2026, 12, 26)
PROFILE = load_yaml(Path(__file__).parents[1] / "config" / "profile.yaml")


def announcement(title, body):
    url = "https://example.edu/events"
    source = Source("Misleading University", url, "discovery", "global", "search_result")
    html = f"<main><h1>{title}</h1>Summer School 13–18 June 2027. {body} Application deadline: 4 January 2027.</main>"
    return prepare_discovery_page(Page(url, "Science or AI", "", html, source, DAY))


def test_course_heading_is_literal_topic_evidence_and_admission_alternatives_stay_together():
    audience = ("The Summer School welcomes master’s students and PhD candidates. "
                "Admission requirements Applicants should hold a relevant degree. "
                "Professionals with equivalent qualifications are also encouraged to apply.")
    page = announcement("Development Economics", f"""
        Other courses Deep Learning, Climate Science. Faculty Professor of Law.
        Course This course introduces the study of poverty and inequality through the analysis
        of household spending and public policy. Learning Objectives Study incentives.
        Level {audience} A background in statistics is advantageous.""")
    row = extract_candidate(page, PROFILE, as_of=DAY)
    assert row.topic_evidence == {"economics": "Development Economics"}
    assert row.eligibility == audience and row.eligibility in page.text
    assert row.summary in page.text and "Faculty" not in row.summary


def test_background_fields_do_not_replace_the_programme_subject():
    page = announcement("Pre-PhD Spring School 2027: Become a Battery Research Pioneer", """
        What awaits you Visit laboratories and talk to researchers about current projects.
        Join a workshop to develop your research presentation skills.
        Who we are looking for Final-year Master's students in chemistry, physics or engineering.
        What we offer Lunch and accommodation.""")
    row = extract_candidate(page, PROFILE, as_of=DAY)
    assert row.primary_topics == ["battery research"] and not row.secondary_topics
    assert topic_zh(row.primary_topics[0]) == "电池研究"
    assert row.topic_evidence["battery research"] in page.text
    assert "engineering" in row.eligibility and not row.discovery_verified


@pytest.mark.parametrize("title,description,topics", [
    ("Doctoral Summer School 2027", "This Doctoral Summer School explores how communities adapt to climate change, examining "
     "the sustainability of consumption and transport.", ["climate", "climate change", "sustainability"]),
    ("Example Spring School 2027", "Bringing together early career researchers, Example Spring School offers a week of "
     "intensive training in qualitative social research methods.", ["social science methods"]),
])
def test_direct_teaching_description_beats_optional_talks_and_discipline_lists(title, description, topics):
    page = announcement(title, f"""
        One or more members of our network organise and host the school each year.
        Location: Example University, Sweden. {description}
        Objectives Encourage exchange between engineering and physics students.
        Optional evening seminar: AI and artificial intelligence.""")
    row = extract_candidate(page, PROFILE, as_of=DAY)
    assert row.topic_keywords == topics and row.summary == description
    assert all(quote in page.text for quote in row.topic_evidence.values())
    assert not row.organizer and not page.source.name


def test_do_not_borrow_teaching_description_from_a_different_school():
    page = announcement("Atlas Spring School 2027", """
        Elsewhere, Example Spring School offers a week of training in qualitative social research methods.""")
    assert "summary" not in discovery_overrides(page)


def test_active_organizer_needs_an_institutional_subject_and_the_same_named_school():
    organizer = "University of Example (Department of Engineering) and ABC"
    sentence = f"As part of our research project, the {organizer} are organizing the Spring School on Waves."
    page = announcement("Spring School on Waves", sentence)
    assert page.source.name == discovery_overrides(page)["organizer"] == organizer
    other = announcement("Spring School on Ecosystems", sentence)
    assert not other.source.name and not discovery_overrides(other)["organizer"]
    assert not announcement("Spring School on Waves", sentence.replace("are organizing", "are funding")).source.name


def test_welcome_does_not_turn_awards_into_eligibility_and_disciplines_stay_attached():
    assert not programme_audience("The Summer School welcomes PhD students to apply for scholarships.")
    audience = ("Doctoral researchers and advanced Master’s students. "
                "The Call is open for all applications from disciplines in the social sciences and law.")
    assert programme_audience(f"Who can apply? {audience} How to apply Submit your CV.") == audience
