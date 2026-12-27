from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.registered_schedule import resolved_schedule
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 27)
PROFILE = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1.0, "USD": 0.95}},
           "hard_filters": {"minimum_duration_days": 4}}
SCHOOL = """
<h2>PhD Summer School on Local Transport 2027</h2>
<h3>Berlin · 14–19 June 2027 · Institute of Planning</h3>
The PhD School is organised by the Planning Research Group, and is kindly sponsored by a society.
<p>Dates: 14–17 June 2027 (lectures &amp; tutorials), 18–19 June 2027 (optional participation in
the 2nd Conference on Local Transport).</p>
Venue: Central University, Berlin – South Campus.
Programme Contents: In-class lectures and tutorials in applied mathematics with practical exercises.
The registration fee for the Annual PhD School on Local Transport 2027 is €75 per participant.
What the registration fee covers: Accommodation, meals and Free registration to the conference.
Travel costs must be covered by the participants.
Eligibility Candidates should: Be enrolled as doctoral students in an eligible member country.
Early career researchers may be accepted if places remain. Application process
<h3>Application deadline: 22 February 2027</h3>
<ul><li>14–17 June 2027 – PhD School: University Hall.</li>
<li>18–19 June 2027 – 2nd Conference on Local Transport: Library.</li></ul>
"""
FIELD = """
<h2>Example Institute: Summer 2027 Archaeological Field School</h2>
We offer three two-week archaeological field school sessions.
Participants receive hands-on training in field archaeology and conservation.
The deadline for scholarship applications is February 15, 2027.
2027 Field Season Dates:
Session 1: Monday, June 7th to Sunday, June 20th, 2027
Session 2: Monday, June 21st to Sunday, July 4th, 2027
Session 3: Monday, July 5th to Sunday, July 18th, 2027
Enrollment for the 2027 field season is now open.
Please forward the application and $250 USD deposit per session.
A special first-session rate of $1850 is available to students registered at a university.
The donation for a single two-week session for non-students is $1950 USD.
"""


def page(html):
    url = "https://training.example.edu/summer"
    source = Source("Training Institute", url, "1", "Europe", "research_training_provider", programme_key="school")
    soup = BeautifulSoup(html, "html.parser")
    return Page(url, soup.h2.get_text(), clean_space(soup.get_text(" ")), html, source, DAY)


def test_teaching_block_excludes_optional_conference_even_if_included_in_price():
    p = page(SCHOOL)
    with evaluation_date(DAY):
        c = apply_hard_filters(extract_candidate(p, PROFILE), PROFILE)
        assert public_tier(c) == "low-fee"
    assert (c.start_date, c.end_date, c.duration_days) == (date(2027, 6, 14), date(2027, 6, 17), 4)
    assert c.sessions == [] and c.deadline == date(2027, 2, 22)
    assert c.fee_eur == 75 and c.funding_available is None and not c.funding_type
    assert c.organizer == "Planning Research Group" and "if places remain" in c.eligibility
    assert "optional participation" in c.duration_evidence and "Travel costs" in c.fee_evidence
    for quote in (c.duration_evidence, c.fee_evidence, c.mode_evidence, c.deadline_evidence):
        assert quote and quote in p.text
    with evaluation_date(date(2027, 2, 23)):
        assert not public_tier(apply_hard_filters(extract_candidate(p, PROFILE), PROFILE))


def test_school_fee_covers_room_and_board_but_not_travel():
    with evaluation_date(DAY):
        row = extract_candidate(page(SCHOOL), PROFILE)
        terms = financial_terms(row)
        assert terms.meals == terms.accommodation == "included"
        assert terms.travel_support == "not_covered" and terms.support_status == "unknown"
        assert "€75" in row.financial_summary and "at your expense" in row.financial_summary
        assert "含食宿，往返差旅自理" in financial_summary_zh(row)
        for text in ("Accommodation, meals excluded", "Accommodation only", "Accommodation, meals at extra cost"):
            other = replace(row, fee_evidence=row.fee_evidence.replace("Accommodation, meals", text))
            assert financial_terms(other).meals == "unknown"


@pytest.mark.parametrize(("overview", "expected"), [
    ("", "applied mathematics"),
    ("The PhD School offers advanced training in circular economy and life cycles. ", "circular economy"),
])
def test_conference_school_topics_exclude_menu_and_host_department(overview, expected):
    html = SCHOOL.replace("The PhD School is organised", overview + "The PhD School is organised")
    html = html.replace("Planning Research Group", "Department of Mechanical Engineering")
    p = page("<div>Home Education Research Events</div>" + html)
    profile = {**PROFILE, "preferred_topics": [
        "education research", "engineering", "applied mathematics", "circular economy",
    ]}
    school = extract_candidate(p, profile, as_of=DAY)
    assert school.organizer == "Department of Mechanical Engineering"
    assert school.topic_keywords == [expected]
    assert school.topic_evidence[expected] in p.text


@pytest.mark.parametrize("before,after", [
    ("optional participation", "compulsory participation"),
    ("Travel costs", "Conference attendance is required. Travel costs"),
    ("14–19 June 2027", "14–19 June 2026"),
    ("14–17 June 2027 – PhD", "14–18 June 2027 – PhD"),
    ("Annual PhD School on Local Transport 2027", "Annual PhD School on Local Transport 2026"),
    ("University Hall.", "University Hall. Second course 21–24 June 2027."),
    ("University Hall.", "Online only."),
    ("€75", "€75 + €800"),
    ("22 February 2027", "22 July 2027"),
    ("<p>Dates:", "<p hidden>Dates:"),
])
def test_unconfirmed_or_conflicting_school_periods_stay_out(before, after):
    p = page(SCHOOL.replace(before, after))
    assert not resolved_schedule(p)
    assert extract_candidate(p, PROFILE, as_of=DAY) is None


def test_field_school_award_date_and_deposit_are_not_the_cutoff_and_cost():
    with evaluation_date(DAY):
        c = apply_hard_filters(extract_candidate(page(FIELD), PROFILE), PROFILE)
        assert not public_tier(c)
    assert [s.duration_days for s in c.sessions] == [14, 14, 14]
    assert (c.start_date, c.end_date, c.duration_days) == (date(2027, 6, 7), date(2027, 7, 18), 14)
    assert all(s.application_deadline is None for s in c.sessions)
    assert c.deadline is None and c.deadline_status == "uncertain" and c.source_conflicts
    assert c.fee_eur == 1852.5 and "$250" not in c.fee_evidence


@pytest.mark.parametrize("before,after", [
    ("Monday, June 7th", "Sunday, June 7th"),
    ("July 18th, 2027", "July 18th, 2028"),
    ("Session 2", "Session 1"),
    ("Session 3", "Other project"),
    ("Enrollment for the 2027", "Enrollment for the 2028"),
    ("is now open", "is closed"),
])
def test_reject_inconsistent_field_season(before, after):
    assert not resolved_schedule(page(FIELD.replace(before, after)))


@pytest.mark.parametrize("html", [SCHOOL, FIELD])
def test_only_fresh_registered_single_programme_pages(html):
    p = page(html)
    assert not resolved_schedule(replace(p, stale_if_error=True))
    assert not resolved_schedule(replace(p, url=p.url + "/linked"))
    assert not resolved_schedule(replace(p, source=replace(p.source, programme_key="")))
    assert not resolved_schedule(replace(p, source=replace(p.source, layer="discovery")))
