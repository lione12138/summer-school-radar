"""Full extraction contracts for registered school calls, independent of the wall clock."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.coverage_adapters import ictp_college
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.registered_call import labelled_call
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml

DAY = date(2026, 12, 28)
PROFILE = load_yaml(Path("config/profile.yaml"))
SCHOOL = "Spring School on Physical Systems"


def _page(body, title=SCHOOL, url="https://example.edu/school/"):
    source = Source(SCHOOL, url, "1", "continental Europe", "research_training_provider",
                    health_id="test-physics", programme_key="test-physics", follow_links=False)
    html = f"<title>{title}</title>{body}"
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(url, title, text, html, source, DAY)


def _record(page, day=DAY):
    with evaluation_date(day):
        row, = extract_with_programme_evidence([page], PROFILE)
        for field in ("duration_evidence", "mode_evidence", "deadline_evidence", "fee_evidence", "funding_evidence"):
            if proof := getattr(row, field):
                assert proof in page.text
        row = apply_hard_filters(row, PROFILE)
        return row, public_tier(row)


FINNISH = f"""<h1>{SCHOOL}</h1>When
<div><time datetime="2027-05-10T00:00:00+03:00">10.</time> –
<time datetime="2027-05-14T23:59:59+03:00">14.5.2027</time></div>
Where Island Campus, Finland. Registration fee €450 Event language English
Application opens: 10th November 2026 Applications deadline: 15th January 2027
Notification of acceptance: by 1st February 2027 Registration opens: 1st February 2027
Registration deadline: 1st March 2027. <a href="/apply">Apply now</a>"""


def test_short_local_dates_and_registration_after_admission():
    page = _page(FINNISH, SCHOOL + " | Example University")
    row, tier = _record(page)
    assert (row.start_date, row.end_date, row.duration_days) == (date(2027, 5, 10), date(2027, 5, 14), 5)
    assert row.organizer == "Example University"
    assert row.location == "Island Campus, Finland"
    assert row.application_opens == date(2026, 11, 10) and row.opening_evidence in page.text
    assert row.deadline == date(2027, 1, 15) and row.fee_eur == 450 and tier == "self-funded"
    assert _record(page, date(2027, 1, 16))[0].deadline_status == "closed"


def test_calendar_summary_uses_the_teaching_section_instead_of_the_payment_instructions():
    payment = "<p>Payment is required after acceptance. Use your enrolment number to complete the transaction.</p>"
    intro = "The school explores the exchange of energy and particles in mesoscopic quantum systems."
    section = f"<h3>School information</h3><div><p>{intro}</p></div>"
    row, _ = _record(_page(payment + FINNISH + section))
    assert row.summary == intro
    assert "summary" not in labelled_call(_page(FINNISH + section + section))


@pytest.mark.parametrize(("old", "new"), [
    ("2027-05-10", "2027-04-10"),
    ("2027-05-14", "2026-05-14"),
    ("14.5.2027", "14.13.2027"),
    ("Finland.", "Online"),
    ("Event language", "Registration fee €300 Event language"),
    ("Event language", "Fully online event"),
    ("Event language", "Applications have been closed"),
    ("Event language", "All places sold out"),
    ("1st March 2027", "1st January 2027"),
    ("Registration opens", "Applications deadline"),
    ("Apply now", "Applications deadline: 21st January 2027"),
    ("Apply now", "Apply now</a><h1>Summer School 2028</h1>"),
])
def test_inconsistent_places_periods_prices_or_admission_dates_never_get_calendar_overrides(old, new):
    page = _page(FINNISH.replace(old, new))
    assert "labelled_period" not in labelled_call(page)
    with evaluation_date(DAY):
        if row := extract_candidate(page, PROFILE):
            assert not public_tier(apply_hard_filters(row, PROFILE))


def test_registered_calendar_is_not_a_discovery_or_stale_page_override():
    page = _page(FINNISH)
    for other in (replace(page, stale_if_error=True), replace(page, url=page.url + "other"),
                  replace(page, source=replace(page.source, follow_links=True, health_id=""))):
        assert "labelled_period" not in labelled_call(other)


def test_german_calendar_reduced_fee_and_competitive_aid_do_not_replace_the_regular_rate():
    page = _page("""<nav><a>Remote Sensing Lecture Series</a></nav><h1>Summer School 2027 on Physical Systems</h1>
        Start: <time datetime="2027-08-22">22. August 2027, 17:00</time>
        Ende: 27. August 2027, 16:00 Ort: Davos, Hotel Central Organisiert von: Alpine Center Vortrag: Students
        Application deadline: 15 March 2027. We welcome applications from graduate students.
        For this programme, we offer up to two competitive travel grants for participants in selected countries.
        Fees: 900 Swiss Francs (exclusive of VAT). This includes accommodation and meals. Reduced fees: 300 Swiss Francs.
        <a href="/apply">Apply now</a>""", "Summer School 2027 on Physical Systems")
    row, tier = _record(page)
    assert row.location == "Davos, Hotel Central" and row.duration_days == 6
    assert row.fee_eur == 990 and "competitive" in row.funding_evidence
    assert not tier


def test_time_first_course_range_does_not_reopen_closed_applications():
    page = _page(f"""<h1>{SCHOOL}</h1>Location: Nice, France Date: 09:00, 20 July 2027, to
        14:00, 23 July 2027 Delivery: In-person Application deadline: 23 November 2026.""")
    row, tier = _record(page)
    assert row.location == "Nice, France" and row.duration_days == 4
    assert row.deadline_status == "closed" and not tier


RESIDENTIAL = f"""<h1>{SCHOOL}</h1>Period: 28 August – 5 September 2027 Application Deadline: 12 July 2027
Tuition fees: 500€ for on campus attendance 250€ for online attendance
PhD students enrolled in doctoral programs of the Department of Engineering are exempt from the payment of the tuition fees.
The School will take place in a residential form at Mountain Institute, 35 Km from Pisa.
<a href="/apply">Apply now</a>"""


def test_only_on_campus_price_applies_despite_local_student_waiver():
    row, tier = _record(_page(RESIDENTIAL))
    assert row.fee_eur == 500 and "250€" in row.fee_evidence and row.mode == "hybrid"
    assert tier == "self-funded"


def test_eligibility_or_menu_does_not_excuse_actual_degree_recruitment():
    page = _page(RESIDENTIAL + "<nav><a>Doctoral Programme</a></nav>")
    assert extract_candidate(page, PROFILE, as_of=DAY)
    assert not extract_candidate(_page(RESIDENTIAL + "Apply to our doctoral programme in physics."), PROFILE, as_of=DAY)


INDICO = "Institute School on Complex Systems | (smr 4234)"
CALL = f"""<div class="conferencetitlelink">{INDICO}</div>
<div class="info_line date">Starts 3 May 2027 Ends 14 May 2027</div>
<div class="info_line location">Trieste, Italy</div>
<div class="description" itemprop="description">An ICTP Meeting Lectures on complex systems for PhD students.
A limited number of grants are available to support selected participants from developing countries.
There is no registration fee.</div>
<a href="https://e-applications.ictp.it/applicant/login/4234">Apply here</a>
<div id="remarks">For applicants requesting financial and/or visa support 3 February 2027For all other applicants 28 February 2027</div>
<div id="deadline">**DEADLINE: 28/02/2027**</div>"""


def _indico(body=CALL):
    return _page(body, INDICO + " (03-14 May 2027)", "https://indico.ictp.it/event/1234/")


def test_grant_cutoff_is_distinct_from_regular_free_registration():
    page = _indico()
    early, tier = _record(page, date(2027, 2, 3))
    assert early.deadline == date(2027, 2, 3) and tier == "competitive"
    assert early.organizer == "ICTP" and early.application_link.endswith("/login/4234")
    late, tier = _record(page, date(2027, 2, 4))
    assert late.deadline == date(2027, 2, 28) and late.fee_eur == 0 and tier == "low-fee"
    assert not late.funding_available and not late.funding_evidence and "grant" not in late.fee
    assert extract_candidate(page, PROFILE, as_of=date(2027, 2, 4)).deadline == late.deadline
    assert not _record(page, date(2027, 3, 1))[1]


@pytest.mark.parametrize(("old", "new"), [
    ("login/4234", "login/4235"),
    ("Starts 3", "Starts 4"),
    ("28/02", "27/02"),
    ("3 February", "3 March"),
    ("Lectures", "Online lectures"),
    ("Lectures", "Cancelled lectures"),
    ("Lectures", "Applications have been closed. Lectures"),
    ("Lectures", "Fully booked. Lectures"),
    ("Lectures", "Lectures 18-24 March 2027"),
    ("For all other applicants", "Unknown"),
    ('id="remarks"', 'id="other"'),
    ('id="remarks"', 'id="remarks"></div><div id="remarks"'),
])
def test_no_indico_confirmation_when_the_call_conflicts(old, new):
    page = _indico(CALL.replace(old, new))
    assert not ictp_college(page)
    assert extract_candidate(page, PROFILE, as_of=DAY) is None
