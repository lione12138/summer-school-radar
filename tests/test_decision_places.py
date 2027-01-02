"""Place counts must describe the full cohort or an explicitly named scope."""

import pytest

from research_school_radar.decision_places import places_note


_FACTS = (
    "Number of participants: Limited to 18 students Registration: Free but mandatory "
    "Selection criteria: Based on a CV and motivation letter "
    "Support: Travel and housing costs will be covered through a travel grant "
    "Further information is available on our website: ht..."
)
_SINGLE = (
    "The Summer School will be activated with at least 30 students. "
    "The maximum number of participants is set to 100 students."
)
_PER_SESSION = (
    "Each session of the Summer School will be activated with at least 6 students. "
    "The maximum number of participants for each session is set to 20 students."
)
_CAMPUS = " The Summer School will be held on campus in Pisa, at Polo Nobili, via A"


@pytest.mark.parametrize(("text", "en", "zh"), [
    ("Quota Approximately 14 students in total", "About 14", "约 14"),
    ("A total of 30 participants will be admitted; the program is conducted in English.", "admit 30", "录取 30"),
    ("Course Capacity Min/Max: 10/20 students", "10 to 20", "10 至 20"),
    ("F2F participation is limited to 50 people Online participation is available via Zoom.",
     "50 in-person", "线下名额上限为 50"),
    ("In-person participation is limited to 23 students.", "23 in-person", "线下名额上限为 23"),
    ("This program will accept up to 15 participants.", "Up to 15", "最多招收 15"),
    ("The course is limited to 36 students.", "Up to 36", "最多招收 36"),
    ("Enrolment is capped at 40.", "Up to 40", "最多招收 40"),
    ("Maximum number of participants: 10", "Up to 10", "最多招收 10"),
    ("Number of participants: 25", "cohort size is 25", "学员人数为 25"),
    ("Up to 45 applicants will be admitted for the summer school.", "Up to 45", "最多招收 45"),
    ("Following the Zoom interviews, 25 applicants will be selected to participate in the school.",
     "select 25", "计划录取 25"),
    (_FACTS, "Up to 18", "最多招收 18"),
    (_FACTS.replace("ht...", "https://school.example.edu/"), "Up to 18", "最多招收 18"),
    (_SINGLE, "At least 30", "至少 30 人开班，最多招收 100"),
    (_SINGLE + _CAMPUS + "lessandro Volta, 4 .", "capped at 100", "最多招收 100"),
    (_SINGLE + " The Summer School will be held on campus, in Pisa, at Dipartimento di Chimica e Chimica "
     "Industriale, Via Moruzzi, 13.", "capped at 100", "最多招收 100"),
    (_PER_SESSION + _CAMPUS, "Each session needs at least 6", "每期至少 6 人开班，每期最多 20"),
])
def test_distinguish_estimates_totals_caps_and_scopes(text, en, zh):
    note = places_note(text)
    assert note and en in note[0] and zh in note[1]
    assert all("%" not in side for side in note)


@pytest.mark.parametrize("text", [
    "For a team of 3–4 students, each will take the lead on one area.",
    "The first 25 applicants will be automatically accepted on a first come, first served basis.",
    "A limited number of bursaries will be available.",
    "The total number of nominations is limited to 15 students.",
    "The school is limited to 30 students per university.",
    "Number of participants: Limited to 18 students Registration: only for partner institutions",
    "A total of 30 participants will be admitted; the program has a separate cap for international students.",
    "Quota Approximately 14 students in total for each lab",
    "F2F participation is limited to 50 people Online participation is capped at 100 people.",
    "Course Capacity Min/Max: 30/20 students",
    "Course Capacity Min/Max: 0/10 students",
    "Participation is limited to 10%.",
    "Registration is limited to 25 minutes.",
    "Up to 25 students will be selected for scholarships.",
    "Enrolment is capped at 12. Registration is limited to 18.",
    "2024 edition. The school is limited to 30 students.",
    "Last year. The school is limited to 30 students.",
    "Nominations from each institution. Registration is limited to 5 students.",
    "Student volunteers. Participation is limited to 20 people.",
    "The school is limited to 30 students. Only for the first group.",
    "Up to 25 students will be selected. This rule no longer applies.",
    _FACTS.replace("Registration:", "per team Registration:"),
    _FACTS.replace("Selection criteria:", "except for alumni Selection criteria:"),
    _FACTS + " An extra 10 seats are reserved for staff.",
    _SINGLE.replace("30 students.", "101 students."),
    _PER_SESSION.replace("Each session of the", "The"),
    _PER_SESSION.replace(" for each session", ""),
    _PER_SESSION + " However, these figures may change.",
    _PER_SESSION + _CAMPUS + "lessandro Volta, 4. Except for the third session.",
    _PER_SESSION + " Maximum capacity: 50.",
    "Previous edition. " + _SINGLE,
    "The minimum is 25. The maximum number of participants is set at 20.",
    "<p>Enrolment is capped at 30.</p>",
])
def test_no_ambiguous_or_conditionally_scoped_places(text):
    assert places_note(text) is None
