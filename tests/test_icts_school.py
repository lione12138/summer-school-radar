from datetime import date

import pytest

from research_school_radar.collector_asia import school_candidate
from research_school_radar.models import Page, Source
from research_school_radar.run_date import evaluation_date

URL = "https://www.icts.res.in/program/physics"
CALL = (
    "Advanced School on Statistical Physics ORGANIZERS Research group "
    "DATE & TIME 10 March 2027 to 21 March 2027 VENUE Ramanujan Lecture Hall, ICTS Bengaluru "
    "Lectures and tutorials in statistical mechanics for PhD students. "
    "APPLICATION DEADLINE 21 January 2027"
)


def school(text=CALL, url=URL):
    source = Source("ICTS Schools", url, "1", "South Asia", "research_institute")
    html = f'<article class="programs">{text}</article>'
    today = date(2026, 12, 29)
    with evaluation_date(today):
        return school_candidate(Page(url, "ICTS", text, html, source, today), {})


def test_advanced_school_uses_only_the_official_article():
    row = school()
    assert row.title == "Advanced School on Statistical Physics"
    assert row.identity_key == "icts:/program/physics:2027-03-10"
    assert row.deadline == date(2027, 1, 21) and row.duration_days == 12
    assert row.location == "Ramanujan Lecture Hall, ICTS Bengaluru"
    for field in (row.summary, row.duration_evidence, row.deadline_evidence, row.mode_evidence):
        assert field and field in CALL
    assert row.fee_eur is None and not row.funding_available


@pytest.mark.parametrize("text", [
    CALL.replace("Advanced School", "Meeting"),
    CALL.replace("Advanced School", "High School"),
    CALL.replace("Lectures and tutorials", "Discussions"),
    CALL.replace("Lectures and tutorials", "<del>Lectures and tutorials</del>"),
    CALL.replace("Ramanujan Lecture Hall, ICTS Bengaluru", "To be confirmed"),
    CALL.replace("21 January", "22 March"),
    CALL.replace("APPLICATION DEADLINE", "Registration deadline"),
    CALL + " Additional dates 01 April 2027 to 07 April 2027.",
    CALL + " Online course.",
    CALL + " PhD admissions.",
    CALL + " Summer Undergraduate Research Program.",
])
def test_school_label_alone_cannot_confirm_training(text):
    with pytest.raises(ValueError):
        school(text)


@pytest.mark.parametrize("extra", [
    "The second week will be an advanced research workshop.",
    "The second week will include talks on recent research.",
    "School and conference dates above.",
])
def test_do_not_use_a_joint_schedule_for_the_school(extra):
    with pytest.raises(ValueError, match="separate"):
        school(CALL.replace("Advanced School", "Winter School") + " " + extra)


def test_official_school_redirected_off_site_is_unusable():
    with pytest.raises(ValueError, match="URL"):
        school(url="https://www.icts.res.in.example.org/program/physics")
