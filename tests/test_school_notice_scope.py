from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.registered_schedule import resolved_schedule
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space

DAY = date(2026, 12, 29)
PROFILE = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1, "USD": 0.95}}}


def _page(html, title="Summer School on Materials"):
    url = "https://example.edu/school"
    source = Source(title, url, "1", "continental Europe", "research_training_provider",
                    health_id="test-materials", programme_key="test-materials", follow_links=False)
    body = f"<title>{title}</title>{html}"
    return Page(url, title, clean_space(BeautifulSoup(body, "html.parser").get_text(" ")), body, source, DAY)


def _extract(page):
    with evaluation_date(DAY):
        row = extract_candidate(page, PROFILE)
        if row:
            for key in ("duration_evidence", "mode_evidence", "fee_evidence", "deadline_evidence"):
                assert getattr(row, key) in page.text
            return apply_hard_filters(row, PROFILE)


NOTICE = """<section><ul>
<li><a href="/admissions">Admissions</a></li><li><a href="/about">About</a></li>
<li><a href="/degree">Doctoral Program in Chemistry</a></li><li><a href="/labs">Labs</a></li>
</ul></section>
<section><h2>Summer School on Materials</h2><p>Time: February 18 - 26, 2027</p>
<p>Course Focus: Materials science and polymers</p>
<p>Fee: 500 USD</p><p>Application Deadline: December 31, 2026</p></section>"""


def test_degree_menu_outside_a_dated_notice_does_not_establish_attendance():
    row = _extract(_page(NOTICE))
    assert row.deadline == date(2026, 12, 31) and row.duration_days == 9
    assert row.mode == "uncertain" and not public_tier(row)
    assert row.fee_eur == 475 and row.summary == "Course Focus: Materials science and polymers"


@pytest.mark.parametrize(("old", "new"), [
    ("<ul>", "Apply to a doctoral program.<ul>"),
    ("<h2>", "<p>Apply for PhD admission</p><h2>"),
    ("<h2>", '<a href="/degree">Doctoral Program in Chemistry</a><h2>'),
    ("<p>Time:", "<p hidden>Time:"),
    ("500 USD", "500 USD Additional Fee: 300 USD"),
])
def test_duplicate_or_incomplete_notice_does_not_hide_recruitment(old, new):
    assert not _extract(_page(NOTICE.replace(old, new)))


DISCOUNT = """<h1>Summer School on Materials</h1>
Period: 14 -21 July 2027 Application Deadline: 14 June 2027
Tuition f ees: 500€ IMPORTANT NOTICE: Bachelor’s (last year), Master’s and PhD students
benefit from a special 50% discount. For them the tuition fees amount to 250€.
PhD students enrolled in doctoral programs of the Department of Chemistry
and supervised by tutors of the Department of Chemistry are exempt from the payment of the tuition fees.
Lessons will be held in Milan, at Science Hall. The program will be activated also in distance learning mode."""


def test_student_discount_and_departmental_waiver_cannot_replace_the_regular_price():
    row = _extract(_page(DISCOUNT))
    assert row.fee_eur == 500 and "250€" in row.fee_evidence and "are exempt" in row.fee_evidence
    assert row.mode == "hybrid" and row.location == "Milan"
    assert public_tier(row) == "self-funded" and not row.funding_available
    assert "Standard €500" in row.financial_summary and "students €250" in row.financial_summary
    assert "常规学费 €500" in financial_summary_zh(row) and "导师条件" in financial_summary_zh(row)
    assert "€250" not in financial_summary_zh(replace(row, fee_evidence="500€"))


@pytest.mark.parametrize("body", [
    DISCOUNT + " Apply for a doctoral program in chemistry.",
    DISCOUNT + " Additional tuition fees: 700€.",
    DISCOUNT.replace("Department of Chemistry", "Department of Chemistry PhD Admissions"),
    DISCOUNT.replace("250€", "200€"),
    DISCOUNT.replace("Lessons will be held", "Lessons might be held"),
])
def test_inconsistent_discounts_and_degree_offers_are_blocked(body):
    assert not _extract(_page(body))


BLENDED = """<ul><li><a href="/offers">Scholarship Offers</a></li></ul>
<h1>CALL FOR APPLICATIONS: Coastal Summer School on Climate | Erasmus+ | 4 ECTS - DEADLINE 13.01.2027</h1>
This school is organised by Port University of Technology (PUT) in cooperation with other partners
as part of an Erasmus+ Blended Intensive Programme.
Programme structure: Online preparation: 31 August – 2 September 2027
On-site Summer School in Port: 6–10 September 2027
Online consultations and project finalisation: 13–17 September 2027
Total workload: 120 hours, including lectures, site visits and online mentoring.
Registration form: <a href="https://example.edu/apply">https://example.edu/apply</a>"""


def test_online_preparation_and_finalisation_are_not_residential_or_selectable_weeks():
    row = _extract(_page(BLENDED))
    assert row.mode == "hybrid" and row.location == "Port"
    assert row.start_date == date(2027, 9, 6) and row.end_date == date(2027, 9, 10)
    assert row.duration_days == 5 and not row.sessions
    assert "Online preparation" in row.duration_evidence and "Online consultations" in row.mode_evidence
    assert row.deadline == date(2027, 1, 13) and row.application_link == "https://example.edu/apply"
    assert not row.funding_available and not row.funding_evidence and public_tier(row) == "unresolved"


@pytest.mark.parametrize("body", [
    BLENDED.replace("On-site", "Optional on-site"),
    BLENDED.replace("site visits", "optional site visits"),
    BLENDED.replace("13–17 September", "8–17 September"),
    BLENDED.replace("13.01.2027", "01.09.2027"),
    BLENDED.replace("On-site Summer School in Port", "On-site Summer School in Milan"),
    BLENDED.replace('href="https://example.edu/apply"', 'href="http://example.edu"'),
    BLENDED.replace("Programme structure:", "<p hidden>Programme structure:</p>"),
    BLENDED + " Summer school fees: 5000 EUR",
    BLENDED + " Applications closed.",
    BLENDED + " Optional session 1: 20–22 September 2027",
])
def test_ambiguous_online_and_on_site_events_remain_unresolved(body):
    assert not resolved_schedule(_page(body))


def test_unregistered_or_stale_notices_cannot_recover():
    for body in (BLENDED, NOTICE, DISCOUNT):
        page = _page(body)
        assert not _extract(replace(page, stale_if_error=True))
        assert not _extract(replace(page, source=replace(page.source, follow_links=True)))
