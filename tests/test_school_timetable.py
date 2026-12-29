"""Registered teaching calendars and affiliation-specific instalments."""
from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.evidence import evidence_url
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms, student_prices
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import build_evidence_packet, RecordAuditConfig
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml


ROOT = "https://school.example.edu/"
REG = ROOT + "registration/"
PLAN = ROOT + "course-schedule/"
TITLE = "Sustainable materials for greener cities"
TODAY = date(2026, 12, 28)
PROFILE = load_yaml(Path("config/profile.yaml"))
SOURCE = Source("University of Lake USC Summer School", ROOT, "1", "Europe", "research_training_provider",
                programme_key="cities", health_id="cities", follow_links=False,
                evidence_urls={"application": REG, "programme": PLAN})
HOME = f"""<title>{TITLE} – Summer school</title>
<nav><a href="{PLAN}">Course Schedule</a></nav><h2>USC 2027</h2><h1>{TITLE}</h1>
<a href="{REG}">REGISTRATION</a>
<h3>21 – 30 June 2027, University of Lake, Cambridge, England</h3>
<h4>Registration Deadline: 4 June 2027</h4><a href="{REG}">Join us now!</a>
<h3>Welcome</h3><p>We welcome you to the Summer School on {TITLE}.
This program brings together students and researchers to study hybrid materials and sustainable design.
Have a pleasant stay in the beautiful city of Cambridge.</p>
<h2>Target Group</h2><p>The USC summer school has been developed for anyone interested in civil engineering.</p>"""
FORM = f"""<title>Registration – {TITLE}</title><nav><a href="{ROOT}">Home</a></nav>
<h2>Registration</h2><h3>Application and fees</h3>
Fees for attending the Programme run into: Normal fees for attending the Programme run into €550/person.
For AU students only the fees run into €450/person. For UL students only the fees run into €350/person.
All fees are payable until June 10, 2027. Payments will be completed in 2 instalments:
1 advance payment of €100, upon registration.
1 payoff payment of €450 (€350 for AU students, 250 for UL students), no later than the application deadline.
Fees include: Welcome cocktail Course attendance Coffee break Lunches at UL – Cambridge Campus
Payment options: Bank transfer
<h2>Application form</h2><form action="/registration/#apply" method="post">
<input type="email"><input type="file"><button type="submit">Submit</button></form>"""
CALENDAR = f"""<title>Course Schedule – {TITLE}</title><nav><a href="{ROOT}">Home</a></nav>
<table><tr><td>Monday 21 June</td><td>Opening Ceremony</td></tr>
<tr><td>Tuesday 22 June</td><td>Wednesday 23 June</td><td>Thursday 24 June</td></tr>
<tr><td>Friday 25 June</td><td>Saturday 26 June</td><td>Sunday 27 June</td></tr></table>
<table><tr><td>Monday 28 June</td><td>Tuesday 29 June</td><td>Wednesday 30 June</td></tr>
<tr><td>10:15 – 11:15</td><td>Practical work (lab course)</td></tr>
<tr><td>Closing Session</td></tr></table>"""


def _page(url, html):
    source = SOURCE if url == ROOT else replace(SOURCE, url=url, notes="Linked from " + ROOT,
                                                 registry_id=SOURCE.source_id)
    doc = BeautifulSoup(html, "html.parser")
    return Page(url, doc.title.get_text(), clean_space(doc.get_text(" ")), html, source, TODAY)


def _pages(home=HOME, form=FORM, calendar=CALENDAR):
    return [_page(ROOT, home), _page(REG, form), _page(PLAN, calendar)]


def _extract(pages, today=TODAY):
    with evaluation_date(today):
        return [apply_hard_filters(row, PROFILE) for row in extract_with_programme_evidence(pages, PROFILE)]


def test_calendar_checks_entire_weekday_sequence_and_uses_ordinary_price():
    pages = _pages()
    row, = _extract(pages)
    with evaluation_date(TODAY):
        assert public_tier(row) == "self-funded"
    assert row.identity_key == "cities:2027" and row.duration_days == 10
    assert row.start_date == date(2027, 6, 21) and row.end_date == date(2027, 6, 30)
    assert row.deadline == date(2027, 6, 4) and row.application_link == REG
    assert row.mode == "in-person" and row.location == "Cambridge, England"
    assert "civil engineering" in row.eligibility and "hybrid materials" in row.summary
    assert not row.funding_available and row.fee_eur == 550
    assert "AU students €450" in row.financial_summary and "UL 学生 €350" in financial_summary_zh(row)
    assert "€100" in row.financial_summary
    assert financial_terms(row).meals == "lunch_included" and financial_terms(row).accommodation == "unknown"
    assert not student_prices(replace(row, fee_eur=350))
    assert financial_terms(replace(row, fee="€100")).meals == "unknown"
    packet = build_evidence_packet(row, pages, None, RecordAuditConfig())
    for field, url in (("duration", ROOT), ("deadline", ROOT), ("fee", REG), ("mode", PLAN)):
        assert evidence_url(row, field) == url
        assert any(s["source_url"] == url and getattr(row, field + "_evidence") in s["text"] for s in packet)
    with evaluation_date(date(2027, 6, 5)):
        assert not any(public_tier(c) for c in _extract(pages, date(2027, 6, 5)))


def test_separate_excursion_expense_stays_with_the_schedule_quote():
    calendar = CALENDAR.replace("Tuesday 29 June</td>",
                                "Tuesday 29 June</td><td>Excursion to Isle * * Own cost</td>")
    row, = _extract(_pages(calendar=calendar))
    assert "Excursion at your expense" in row.financial_summary and "校外考察自费" in financial_summary_zh(row)
    assert row.mode_evidence in _page(PLAN, calendar).text and "Own cost" in row.mode_evidence
    assert row.fee_eur == 550 and "Own cost" not in row.fee_evidence


@pytest.mark.parametrize("section,old,new", [
    ("home", "USC 2027", "USC 2026"),
    ("home", "21 – 30", "21 – 29"),
    ("home", "4 June 2027", "24 June 2027"),
    ("home", "stay in", "online classes in"),
    ("home", "hybrid materials", "hybrid teaching"),
    ("home", "Welcome", "Welcome. Applications closed"),
    ("home", "Target Group", "Other deadline: May 5, 2027"),
    ("home", '">Join us now!', '-other">Join us now!'),
    ("form", "€550", "€600"),
    ("form", "€450/person", "€475/person"),
    ("form", "€100", "€50"),
    ("form", "250 for UL", "250 for SU"),
    ("form", "10, 2027", "10, 2026"),
    ("form", "– Cambridge", "– Boston"),
    ("form", "Bank transfer", "Extra €80"),
    ("form", "Bank transfer", "Additional charge required"),
    ("form", "Bank transfer", "Applications close May 13, 2027"),
    ("form", "/registration/#apply", "https://example.com/phd-application"),
    ("form", 'type="submit"', 'type="submit" formaction="https://other.example.edu/"'),
    ("form", 'type="submit"', 'type="submit" disabled'),
    ("form", "Registration –", "Registration 2026 –"),
    ("calendar", "Sunday 27 June", "Monday 27 June"),
    ("calendar", "<td>Thursday 24 June</td>", ""),
    ("calendar", "30 June", "29 June"),
    ("calendar", "Practical work (lab course)", "Coffee at the campus"),
    ("calendar", "10:15", "13:15"),
    ("calendar", "10:15", "34:15"),
    ("calendar", "Opening Ceremony", "Opening Ceremony * Own cost"),
    ("calendar", "Closing Session", "Closing Session 2026"),
    ("calendar", "Home", "Different school"),
])
def test_unverified_fees_calendars_and_links_remain_unpublished(section, old, new):
    html = {"home": HOME, "form": FORM, "calendar": CALENDAR}[section]
    assert old in html
    assert not _extract(_pages(**{section: html.replace(old, new)}))


@pytest.mark.parametrize("index", [0, 1, 2])
def test_all_three_registered_documents_must_be_present_and_fresh(index):
    pages = _pages()
    assert not _extract(pages[:index] + pages[index + 1:])
    pages[index].stale_if_error = True
    assert not _extract(pages)
