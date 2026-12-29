from types import SimpleNamespace

import pytest

from research_school_radar.audience_facets import audience_levels, undergraduate_eligible_audience


@pytest.mark.parametrize("eligibility", [
    "Applicants must be: Pursuing an undergraduate degree. U.S. citizens only.",
    "Must be an undergraduate currently enrolled in a 2- or 4-year program.",
    "Students must be US nationals enrolled/continuing in STEM undergraduate programs.",
    "You must be enrolled at an undergraduate institution this summer.",
    "Applicants must be enrolled as undergraduates in Fall 2027.",
    "Applicants currently pursuing a bachelor's degree in statistics.",
    "Full-time registered undergraduates or graduates at your home university.",
    "Upper-level undergraduate and graduate students in physics.",
    "The programme is open to final-year undergraduate and master's students.",
    "Undergraduates and PhD students may apply.",
    "Master's students and advanced Bachelor's students are eligible to apply.",
    "Be a currently-enrolled, full-time, non-Stanford undergraduate student at a US university.",
    "Be an undergraduate college student. Applicants must not already hold a bachelor's degree.",
    "Undergraduate students from all backgrounds are encouraged to apply.",
    "We welcome applications from mature, well-qualified undergraduates.",
    "Applicants must be undergraduates: enrolled at universities in Asia.",
    "The project is open to undergraduate students mentored by PhD candidates.",
    "Undergraduate students must be nominated by their home institution.",
    "Eligible applicants must have one semester of undergraduate study remaining.",
    "Enrollment in an accredited college or university as an undergraduate in Fall 2027.",
    "Full-time sophomore and junior undergraduate students enrolled at a university.",
    "Applications are sought from current undergraduate students at partner universities.",
    "Four-year college students: Current undergraduate students, from first-year through seniors.",
    "Undergraduates currently attending any U.S. university are eligible.",
])
def test_explicit_undergraduate_audience_is_also_browsable(eligibility):
    assert undergraduate_eligible_audience(eligibility)
    row = SimpleNamespace(title="", eligibility=eligibility, target_level="", summary="")
    assert "undergraduate" in audience_levels(row)


@pytest.mark.parametrize("eligibility", [
    "", "University students from all countries.", "Research Experiences for Undergraduates",
    "Master's students who have already completed an undergraduate degree.",
    "Applicants need a BSc degree.", "A bachelor's degree is required.",
    "Applicants must not already hold a bachelor's degree.",
    "Applicants must have completed two years of undergraduate coursework.",
    "Research is designed with undergraduate participation in mind.",
    "You will mentor undergraduate students and assist the teaching staff.",
    "Undergraduate students will serve as mentors for high school students.",
    "This course is taught by undergraduate students.",
    "Applicants must teach an undergraduate course.",
    "Our introductory course is open to undergraduate students.",
    "Previously enrolled undergraduate students took part in 2025.",
    "Last year we welcomed undergraduates to the lab.",
    "Previous cohorts were open to undergraduate students.",
    "Students planning to pursue an undergraduate degree.",
    "Undergraduate students are not eligible to apply.",
    "Undergraduates cannot apply. Graduate students may apply.",
    "Open to graduate students only, not undergraduates.",
    "The programme is not open to undergraduate students.",
    "Students not currently pursuing an undergraduate degree.",
    "Students enrolled in an undergraduate degree are ineligible.",
    "Applications from undergraduate students are not accepted.",
    "Funding is available for undergraduate students.",
    "Travel grants are open to undergraduates.",
    "Undergraduate students are not permitted to apply.",
    "No undergraduate students may apply.",
    "Undergraduates from the host university took part last year.",
    "Graduate students must be willing to supervise undergraduate students.",
    "Applicants must have experience pursuing an undergraduate degree.",
    "Applicants were previously enrolled in an undergraduate program.",
    "Undergraduate students are eligible to attend the lectures only.",
    "A separate course for undergraduate students is available.",
    "Applicants who are pursuing an undergraduate degree may not apply.",
])
def test_no_inference_from_title_course_previous_study_or_exclusions(eligibility):
    assert not undergraduate_eligible_audience(eligibility)


def test_generic_browsing_can_still_include_an_explicit_title():
    row = SimpleNamespace(title="Undergraduate Summer Research", target_level="", eligibility="", summary="")
    assert audience_levels(row) == ["undergraduate"]
    assert not undergraduate_eligible_audience(row.eligibility)
