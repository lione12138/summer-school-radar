from datetime import date, timedelta

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.registered_schedule import resolved_schedule
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 27)
START = date(2027, 6, 21)
END = date(2027, 7, 2)
URL = "https://school.example.edu/2027"
FORM = "https://forms.example.org/graduate-school/apply"


def week(number, label):
    start = START + timedelta(weeks=number-1)
    days = "".join(f"<h3>{start+timedelta(days=d):%A %d %B %Y}</h3> Lectures and exercises." for d in range(5))
    return f"<h3>Week {number} · {label}</h3>{days}"


HTML = f"""
<h1>Example Graduate Summer School 2027</h1>
Advanced course / School From June 21, 2027 to July 02, 2027
Venue: Auditorium - Example University Places are limited to 40 participants.
Attending the colloquium (open for everybody) is free but registration is compulsory
<a href="https://events.example.org/public">Colloquium form</a>
Registration for the colloquium is not necessary for those participating at Example School.
They will be added to the attendance list.
Registration deadline 28 / 05 / 2027
<h2>Introduction</h2>
This summer school will provide graduate courses in computational methods and statistics.
The programme is aimed primarily at doctoral students and early-career researchers.
The school takes place at the Example University, London.
<h2>Schedule</h2>
{week(1, "21–25 June 2027")}
{week(2, "28 June – 2 July 2027")}
<h2>Registration</h2>
Registration fee €160 Accommodation grants Request one when you apply
First call Application deadline 28 February 2027 Decision 30 March 2027 Registration and payment deadline 16 April 2027
Second call Application deadline 30 April 2027 Decision 10 May 2027 Registration and payment deadline 28 May 2027
Registration covers participation in all school activities, as well as coffee breaks and lunches.
<ol><li>Submit your application through the application form. There are two calls for applications.
<a href="{FORM}">Apply</a></li></ol>
<h3>Accommodation grants</h3>
Example University offers grants to cover the accommodation during the activity.
You can request one in the application form. Resolutions for accommodation grants will be included in the decisions.
"""


def example(html=HTML, key="graduate", stale=False):
    src = Source("Example University Graduate School", URL, "1", "Europe", "research_training_provider",
                 programme_key=key)
    return Page(URL, "Graduate Summer School 2027", clean_space(BeautifulSoup(html, "html.parser").get_text(" ")),
                html, src, DAY, stale_if_error=stale)


def test_weekly_agenda_is_not_an_option_or_a_pair_of_payment_windows():
    page = example()
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(page, {}), {})
        assert (row.start_date, row.end_date, row.duration_days) == (START, END, 12)
        assert not row.sessions and row.deadline == date(2027, 4, 30)
        assert "First call" in row.deadline_evidence and "Second call" in row.deadline_evidence
        assert row.fee_eur == 160 and "free public colloquium" in row.summary
        assert "automatically included" in row.summary and row.application_link == FORM
        assert row.organizer == "Example University" and row.location == "Example University, London"
        assert row.mode == "in-person" and public_tier(row) == "competitive"
        assert financial_terms(row).accommodation == "conditional"
        for evidence in (row.duration_evidence, row.deadline_evidence, row.funding_evidence,
                         row.mode_evidence, row.fee_evidence):
            assert evidence and evidence in page.text
    assert extract_candidate(page, {}, as_of=date(2027, 5, 1)).deadline_status == "closed"


@pytest.mark.parametrize("before,after", [
    ("21–25 June", "21–24 June"),
    ("28 June – 2 July", "27 June – 2 July"),
    ("Monday 28 June", "Tuesday 28 June"),
    ("Monday 28 June 2027", "Wednesday 3 September 2025"),
    ("Friday 02 July 2027", ""),
    ("Week 2", "Session 2"),
    ("Week 2", "Week 3"),
    ("July 02, 2027", "July 03, 2027"),
    ("</h1>", "</h1> Bonus dates: 10 to 15 July 2027."),
    ("</h1>", "</h1> Choose one week or both."),
    ("</h1>", "</h1> Register for week 1 or week 2."),
    ("</h1>", "</h1> Applications are closed."),
    ("</h1>", "</h1> The school takes place at the Example University, Paris."),
    ("</h1>", "</h1> The first week is online."),
    ("</h1>", "</h1> Additional course fee €200."),
    ("</h1>", "</h1> Grants apply to the first call only."),
    ("€160", "€160.50"),
    ("€160", "free"),
    ("€160", "<span hidden>€160</span>"),
    ("free but registration", "paid and registration"),
    ("not necessary", "also necessary"),
    ("all school activities", "each week"),
    ("30 April 2027", "30 January 2027"),
    ("28 / 05 / 2027", "27 / 05 / 2027"),
    ("16 April 2027", "16 July 2027"),
    ("offers grants", "no longer offers grants"),
    ("Second call", "Separate call"),
    (FORM, "javascript:void(0)"),
    (FORM, "https://["),
    ("</li>", f'<a href="{URL}">Apply</a></li>'),
    ("</ol>", f'</ol><a href="{URL}">Apply now</a>'),
    ("the Example University, London.", "another university."),
])
def test_disagreement_or_partial_evidence_does_not_resolve_a_schedule(before, after):
    assert before in HTML
    assert not resolved_schedule(example(HTML.replace(before, after)))


def test_only_single_registered_current_pages_can_resolve_the_two_weeks():
    assert not resolved_schedule(example(stale=True))
    assert not resolved_schedule(example(key=""))
    row = example()
    row.source.layer = "discovery"
    assert not resolved_schedule(row)


def test_application_and_payment_calendar_with_an_old_teaching_day_stays_unpublished():
    page = example("""
    <h1>Energy Summer School</h1>
    Apply now for the Energy Summer School, which takes place from 22 August to 27 August 2027 in Ascona, Switzerland.
    Application until 31 January 2027. The application period runs from 30 November 2026 to 31 January 2027.
    <h3>Sunday, 22 August 2027</h3><h3>Wednesday, 3 September 2025</h3><h3>Friday, 27 August 2027</h3>
    Admission Decisions 15–19 February 2027. Accepted Participants Confirm Their Place 15 February – 15 March 2027.
    The participation fee consists of a CHF 380 registration fee and a CHF 1000 board and accommodation fee.
    Pay CHF 150 of the registration fee. A limited number of grants is available.
    """)
    assert not resolved_schedule(page)
    assert extract_candidate(page, {}, as_of=DAY) is None
