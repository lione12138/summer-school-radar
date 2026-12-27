"""Physical instruction is a requirement on a specific call, not a property of an institution."""
from datetime import date

import pytest

from research_school_radar.attendance import onsite_evidence
from research_school_radar.extract import extract_candidate
from research_school_radar.models import Page, Source


DAY = date(2026, 12, 27)
START = date(2027, 6, 1)
END = date(2027, 8, 6)
DATES = "1 June to 6 August 2027"
HOST = "https://institute.example.edu/training"
LAB = "Fellows are expected to work in the laboratory full-time throughout the 10-week program."


def page(body, *, key="research", provider="research_training_provider", stale=False):
    source = Source("University", HOST, "1", "Europe", provider, programme_key=key)
    text = f"Summer School. {body} Application deadline: 12 March 2027."
    return Page(HOST, "Summer School", text, "", source, DAY, stale_if_error=stale)


def evidence(body, *, cohort=True, **kwargs):
    record = page(body, **kwargs)
    result = onsite_evidence(record, START, END, DATES, cohort=cohort)
    if result:
        assert result[1] in record.text
    return result


@pytest.mark.parametrize("sentence", [
    LAB,
    "Each REU participant will spend the summer working on a research project in the lab of their faculty advisor.",
    "Students accepted into the Summer Fellowship will: Gain hands-on research experience: "
    "Work in a faculty mentor's research laboratory and participate in biomedical experiments.",
    "In a typical week, you spend most of your time conducting hands-on research "
    "under your mentor’s direction in her lab.",
    "Full-time hands-on biomedical research this summer. Work side-by-side with scientists on research "
    "projects at an R1 research university. This includes immersive training in clinical labs.",
])
def test_own_research_placement_in_a_lab_is_distinct_from_a_facility_or_tour(sentence):
    text = f"{DATES}. {sentence}"
    assert evidence(text)[0] == ""
    assert not evidence(text, key="")
    assert not evidence(text, cohort=False)
    assert not evidence(text, stale=True)
    assert not evidence(text.replace("2027", "2026"))
    assert not evidence(text + " The opening week is virtual.")
    assert not evidence(f"{DATES}. Last year: {sentence}")


@pytest.mark.parametrize("sentence", [
    LAB.replace("10-week", "3-week"),
    LAB.replace("expected", "not expected"),
    LAB.replace("work in", "tour"),
    "You may be placed in a wet lab or a dry lab, depending on your interests.",
    "The department is located in a busy research laboratory. Stipends and campus housing are available.",
    "A summer of hands-on research. Join the lab for a day.",
    "Full-time hands-on biomedical research this summer. Work side-by-side with scientists at a research university.",
    LAB + " This year's programme is hybrid.",
    LAB + " You can work from home.",
    LAB + " Virtual classroom sessions occur every week.",
    LAB + " Free video lectures Learn economics online during the first week of school.",
])
def test_no_mode_from_background_lab_details_or_conflicting_formats(sentence):
    assert not evidence(f"{DATES}. {sentence}")


def test_virtual_tour_is_separate_from_virtual_participation():
    video = "For more videos, please visit the Faculty of Sciences virtual tour ."
    text = f"{DATES}. {video} {LAB}"
    assert evidence(text) == ("", LAB)
    assert not evidence(text + " The first week is virtual.")
    assert not evidence(text.replace("Faculty", "hybrid Faculty"))
    assert not evidence(f"{DATES}. {video}")


def test_full_attendance_requires_the_same_research_site_and_commuting_obligation():
    body = (f"Program dates: {DATES}. Attendance is required for the 10-week duration. "
            "Applicants participate in research projects at the SCRC Own transportation and housing arrangements. "
            "SCRC is located in Durham, near the university.")
    assert evidence(body)[0] == "Durham"
    for missing in ("Attendance is required", "Own transportation", "SCRC is located", "10-week"):
        assert not evidence(body.replace(missing, ""))
    assert not evidence(body.replace("duration.", "duration only for mentors."))


def test_date_bound_campus_and_institute_locations():
    campus = f"Summer School to be held on the West Lake campus {DATES}."
    institute = (f"Workshop Location The Training Institute will be held at Example University in Durham. "
                 f"The Summer Training Institute will be offered {DATES}.")
    assert evidence(campus, cohort=False)[0] == "West Lake campus"
    assert evidence(institute, cohort=False)[0] == "Example University in Durham"
    assert not evidence(institute.replace("Training Institute will be offered", "other course will be offered"),
                        cohort=False)
    assert not evidence(institute.replace("Workshop Location", "Website"), cohort=False)
    assert not evidence(campus.replace("held", "held virtually"), cohort=False)
    assert not evidence(campus.replace("held", "held previously"), cohort=False)
    assert not evidence(f"Information session: {campus}", cohort=False)
    assert not evidence(campus.replace(DATES, "next July") + DATES, cohort=False)
    candidate = extract_candidate(page(campus), {}, as_of=DAY)
    assert candidate.mode == "in-person" and candidate.mode_evidence in campus
    assert extract_candidate(page(campus + " Other school: 4 to 8 September 2027."), {}, as_of=DAY).mode == "uncertain"


def test_study_visits_require_physical_teaching_and_course_transport():
    body = (f"Date Range {DATES}. Course in remote sensing. How you will learn Classroom sessions and case studies, "
            "a study visit to a wetland site for collecting data. Includes tuition, the study visit, "
            "local transport for course activities and lunch.")
    assert evidence(body, key="", cohort=False)
    assert not evidence(body, provider="university", cohort=False)
    for clue in ("Classroom sessions", "local transport", "study visit to", "Date Range"):
        assert not evidence(body.replace(clue, ""), cohort=False)
    assert not evidence(body + " Remote teaching is available.", cohort=False)
    assert not evidence(body.replace("the study visit", "but excludes the study visit"), cohort=False)
    assert not evidence(body.replace("study visit to", "optional study visit to"), cohort=False)


def test_registered_summer_school_requires_evidence_beyond_an_address():
    subtitle = f"Summer school in cultural history from {DATES} in Tours Closing date for applications."
    workshop = "The discussions at the Villa Rabelais will continue. The fee covers accommodation and meals during the week."
    assert evidence(f"{subtitle} {workshop}", cohort=False)[0] == "Tours"
    assert not evidence(subtitle, cohort=False)
    assert not evidence(f"{subtitle} {workshop}", cohort=False, key="")
    assert not evidence(f"{subtitle} {workshop}".replace("will continue", "will not continue"), cohort=False)
    site = f"ABCD 2027 takes place on {DATES} at the Study Center Gerzensee, Switzerland."
    resources = "Free video lectures Learn economics online Short lectures can be watched in any order."
    assert evidence(site + " " + resources, cohort=False)[0] == "Study Center Gerzensee, Switzerland"
    assert not evidence(site.replace("ABCD 2027", "ABCD 2026"), cohort=False)
    assert not evidence(site + " " + resources + " Online attendance is possible.", cohort=False)
