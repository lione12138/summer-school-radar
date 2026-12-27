"""A programme's learning goals and attendance rules take precedence over a keynote biography."""
from datetime import date

import pytest

from research_school_radar.discovery_content import discovery_overrides, prepare_discovery_page
from research_school_radar.extract import extract_candidate
from research_school_radar.fee_extraction import required_participant_fee
from research_school_radar.models import Page, Source
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 28)


def test_registration_amount_and_inclusions_keep_credit_hours_and_cancellation_charges_separate():
    detail = "The registration fees are €550, covering tuition, meals and a social dinner."
    text = f"Fee: €550, including tuition and lunches Credits: 3 ECTS. Costs {detail} A 30 euro cancellation fee applies."
    assert required_participant_fee(text) == {"fee": "€550", "fee_evidence": detail}
    assert required_participant_fee(text.replace("are €550", "are €650"))["source_conflicts"]


AIM = ("By the end of the winter school, participants will understand the economics of sustainable "
       "energy systems and apply their research to sustainability challenges.")
PRIMARY = "The programme targets PhD students in economics."
AUDIENCE = (PRIMARY + " Professionals are also welcome. Master’s and bachelor’s students may also "
            "be eligible depending on their background.")
OPENING = ("The winter school will open on Friday, January 8, with a keynote lecture (also streamed online). "
           "From Monday, January 11, all classes will take place in person.")
HTML = f"""<main>
    <h1>Winter School in Energy Economics 2027</h1>
    <p>NOTICE: Apply through our university webpage. 8–15 January 2027. Application deadline: 4 January 2027.</p>
    <h2>Aim</h2><p>{AIM}</p><h2>Workload</h2><p>24 hours of study.</p>
    <h2>Who can apply</h2><p>{AUDIENCE}</p>
    <h2>Admission Requirements</h2><p>A letter of motivation is required.</p>
    <h2>Schedule</h2><p>{OPENING}</p>
    <p>Keynote lecture: Urban Design. Friday 08/01/2027, 17:00 CET, hybrid mode</p>
    <p>Our speaker is a professor of architecture, design and agriculture.</p>
    <p>Opening (can be attended online)</p><p>The registration fees are €500, covering tuition and lunches.</p>
</main>"""


def page(html):
    source = Source("Search", "https://example.edu/school", "discovery", "global", "search_result")
    return prepare_discovery_page(Page(source.url, "", "", html, source, DAY))


def test_course_overview_and_attendance_keep_their_literal_qualifications():
    document = page(HTML)
    profile = {"preferred_topics": ["economics", "architecture", "design", "agriculture"],
               "financial_access": {"approximate_currency_to_eur": {"EUR": 1}}}
    with evaluation_date(DAY):
        row = extract_candidate(document, profile)
    assert row.summary == AIM and row.eligibility == AUDIENCE
    assert row.mode == "in-person" and row.mode_evidence == OPENING
    assert all(quote in document.text for quote in (row.summary, row.eligibility, row.mode_evidence, row.fee_evidence))
    assert "architecture" in document.text and "economics" in row.topic_keywords
    assert not set(row.topic_keywords) & {"architecture", "design", "agriculture"}
    assert row.fee_eur == 500 and row.deadline == date(2027, 1, 4) and not row.discovery_verified


@pytest.mark.parametrize("changed", [
    HTML.replace("all classes", "some classes"),
    HTML.replace("winter school will open", "summer school will open"),
    HTML.replace("Urban Design", "Urban Design. The whole school will also run in"),
    HTML.replace(OPENING, OPENING + " " + OPENING),
    HTML.replace("</main>", "Participants can attend online.</main>"),
    HTML.replace("</main>", "The course is hybrid.</main>"),
    HTML.replace("</main>", "Virtual attendance is available.</main>"),
])
def test_stream_override_requires_one_same_school_statement_and_no_other_remote_option(changed):
    assert discovery_overrides(page(changed)).get("mode") != "in-person"


def test_award_eligibility_cannot_be_combined_with_programme_admission():
    fields = discovery_overrides(page(HTML.replace("their background", "their scholarship status")))
    assert fields["eligibility"] == PRIMARY


def test_ambiguous_or_other_edition_objective_is_not_used_as_the_summary():
    for changed in (HTML.replace("</main>", f"Aim {AIM} Workload</main>"),
                    HTML.replace("end of the winter school", "end of the summer school")):
        assert "summary" not in discovery_overrides(page(changed))
