from datetime import date

import pytest

from research_school_radar.eligibility import programme_audience
from research_school_radar.run_date import evaluation_date


NAME = "Example Undergraduate Summer Research Program"
INVITATION = (
    f"The {NAME} (EUSRP) welcomes carefully selected undergraduate students from around the world "
    "for a rich mathematical research experience from June to July."
)
INTRO = f"2027 {NAME} June 1 - July 31, 2027 Description {INVITATION}"
LIST = (
    "Research Projects Project 01: Geometry. Project 02: Ocean modelling. "
    "Research students should have taken mathematics and statistics courses."
)
CALL = (f"{INTRO} Most of the funding supports student expenses. {LIST} "
        "Student Applications The EUSRP 2027 student application form is now open.")


def test_intake_invitation_outranks_individual_project_coursework():
    with evaluation_date(date(2026, 12, 29)):
        assert programme_audience(CALL) == INVITATION
        assert programme_audience(CALL.replace("Example", "Pacific")) == INVITATION.replace("Example", "Pacific")
        assert programme_audience(CALL.replace("Project 02", "Project 2")) == INVITATION
    with evaluation_date(date(2028, 1, 1)):
        assert not programme_audience(CALL)


@pytest.mark.parametrize("text", [
    CALL.replace("July 31, 2027", "July 31, 2026"),
    CALL.replace("June 1 - July 31", "June 31 - July 31"),
    CALL.replace("Description The Example", "Description The Other"),
    CALL.replace("welcomes", "no longer welcomes"),
    CALL.replace("students from", "students from local institutions and guests from"),
    CALL.replace("research experience", "research fellowship"),
    CALL.replace("The EUSRP 2027", "The EUSRP 2026"),
    CALL.replace("The EUSRP 2027", "The ZSRP 2027"),
    CALL + " Student Applications No additional places available.",
    CALL.replace(INVITATION, "The institute sponsors research."),
    CALL.replace("Research Projects", "Applicants must be permanent residents. Research Projects"),
    CALL + " Only students at partner institutions may apply.",
    CALL + " International applicants are not eligible.",
    "Archived edition. " + CALL,
    CALL + " " + CALL.replace("2027", "2028"),
])
def test_ambiguous_catalogue_cannot_publish_a_track_requirement_or_global_invitation(text):
    with evaluation_date(date(2026, 12, 29)):
        assert not programme_audience(text)


def test_standalone_call_keeps_its_own_prerequisite():
    sentence = "Research students should have completed two semesters of statistics."
    assert programme_audience(sentence) == sentence
