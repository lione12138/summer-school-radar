"""Offline regressions for the December 2026 official registration and price cases."""

from datetime import date

import pytest
from bs4 import BeautifulSoup

from research_school_radar import collector_ellis as ellis
from research_school_radar.ai_home import merge_ai_for_homepage
from research_school_radar.extract import extract_candidate
from research_school_radar.fee_extraction import _extract_fee, _fee_to_eur
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source


PROFILE = {"financial_access": {"approximate_currency_to_eur": {"GBP": 1.2, "EUR": 1}}}
AS_OF = date(2026, 12, 22)
SOURCE = Source("Institute", "https://example.org/course", "1", "Europe", "school")


@pytest.fixture(autouse=True)
def december_snapshot(monkeypatch):
    class FixtureDate(date):
        @classmethod
        def today(cls):
            return AS_OF

    for module in ("ai_home", "collector_ellis", "filter", "models"):
        monkeypatch.setattr(f"research_school_radar.{module}.date", FixtureDate)


def course(body, deadline="Application deadline: 15 February 2027."):
    page = Page(
        SOURCE.url, "Research Summer School",
        f"Research Summer School. In-person. 14–18 June 2027. {deadline} {body}",
        "", SOURCE, AS_OF,
    )
    candidate = extract_candidate(page, PROFILE, as_of=AS_OF)
    assert candidate is not None
    return apply_hard_filters(candidate, PROFILE)


def ai_field(value, evidence):
    return {"value": value, "evidence_ids": ["E1"], "resolved_evidence_texts": [evidence]}


def enrich(candidate, **fields):
    item = {"page_url": candidate.source_url, "llm_extraction": fields}
    return merge_ai_for_homepage([candidate], [item], PROFILE)[0]


def test_desy_salary_and_travel_reimbursement_do_not_become_fees():
    salary = "The students will receive a salary of 28,50 Euro per day and at least partial reimbursement of travel costs."
    raw = course("They will get DESY Hostel accommodation provided free-of-cost during the full programme period. " + salary)
    assert "salary" in raw.funding_type
    assert "28,50" in raw.funding_evidence
    assert raw.financial_access_status == "funded"
    assert financial_terms(raw).accommodation == "covered"
    assert financial_terms(raw).travel_support == "offered"
    for value in ("EUR 28.50", "No participant fee is stated. Students receive a salary of 28.50 Euro per day."):
        enriched = enrich(raw, fee=ai_field(value, salary))
        assert not enriched.fee and enriched.fee_eur is None and not enriched.fee_evidence
    assert not raw.fee and raw.fee_eur is None


def test_ncas_price_table_takes_precedence_over_cancellation_charge():
    charge = "Attendee cancellations are subject to a £50 administration fee."
    body = "Full price: £3300 Educational Price: £2200. " + charge
    c = course(body)
    assert c.fee_eur == 3960 and not c.fully_qualified
    assert [o.amount for o in financial_terms(c).fee_options] == [3300, 2200]
    assert not _extract_fee(charge) and _fee_to_eur(charge, PROFILE) is None
    uncertain = course("Prices to be announced.")
    assert enrich(uncertain, fee=ai_field("£50", "Tuition fee £3300. " + charge)).fee_eur is None


@pytest.mark.parametrize("text", [
    "Cancellation fee: £50.",
    "Administration fee: EUR 75.",
    "These funds will cover the registration fee up to a maximum of 800 EUR.",
    "Registration grants of EUR 500 are available.",
])
def test_ancillary_amount_alone_is_not_a_ticket(text):
    assert _extract_fee(text) == ""
    assert _fee_to_eur(text, PROFILE) is None


def test_embl_prices_and_adjacent_restriction_survive_together():
    referral = "For full details, please refer to our dedicated support page for available fee waivers and travel grants."
    c = course("Academia £975.00 Industry* £1,275.00. "
               "Financial assistance is available to a limited number of participants attending this course. " + referral)
    terms = financial_terms(c)
    assert [(o.amount, o.conditions) for o in terms.fee_options] == [(975, "academia"), (1275, "industry")]
    assert c.fee_eur == 1170 and not c.fully_qualified
    assert "limited number" in c.funding_evidence and "travel grants" in c.funding_evidence
    assert terms.support_status == terms.travel_support == "conditional"
    referral_only = financial_terms(course(referral))
    assert referral_only.support_status == referral_only.travel_support == "unknown"


def test_febs_early_career_award_does_not_reduce_any_ticket_price():
    c = course("STUDENTS/POSTDOCS EUR 850 ACADEMIC EUR 1400 INDUSTRY EUR 1800. "
               "A limited number of FEBS Registration Grants are available to support early-career scientists. "
               "These funds will cover, partly or fully, the registration fee (up to a maximum of 800 EUR per person).")
    terms = financial_terms(c)
    assert [(o.amount, o.conditions) for o in terms.fee_options] == [
        (850, "students/postdocs"), (1400, "academic"), (1800, "industry")
    ]
    assert c.fee_eur == 850 and "800 EUR" in c.funding_evidence
    assert terms.support_status == "conditional" and not c.fully_qualified


def test_remote_auditing_cannot_reopen_lot_physical_enrolment():
    closed = "In-person registration for the LOT Winter School 2027 has now closed."
    body = closed + " However, registration to audit certain courses online remains open. The fee is 50 euros per course."
    raw = course(body, deadline="")
    assert raw.deadline_status == "closed" and raw.mode == "online"
    assert raw.fee_eur is None and "closed" in raw.deadline_evidence
    ai = enrich(raw, registration_status=ai_field("open", body),
                application_deadline=ai_field("2027-01-04", "Online auditing closes January 4, 2027."))
    assert ai.deadline is None and ai.deadline_status == "closed" and not ai.fully_qualified
    unknown = course("Registration open.", deadline="")
    assert enrich(unknown, registration_status=ai_field("open", "Registration open.")).deadline_status == "uncertain"


def test_ellis_physical_registration_row_and_its_source_win_over_remote_ticket(monkeypatch):
    official = "https://example.org/event"
    content = ("Early registration €550 Until December 15, 2026 "
               "Late registration €650 December 16, 2026 – January 4, 2027 "
               "Virtual participation €200 Registration until January 24, 2027")
    card = BeautifulSoup('<span class="italic">25/01/27 - 29/01/27</span>'
                         '<span class="italic">NOBIS, Brunico/Bruneck</span>', "html.parser")
    c = ellis._ellis_candidate("ELLIS Winter School at Unit Trento", SOURCE.url, ellis._ellis_location(card),
                               card.get_text(), ellis._ELLIS_DATE.search(card.get_text()), [], PROFILE)
    pages = {SOURCE.url: {"links": [{"href": official}]}, official: {"text": content}}
    monkeypatch.setattr(ellis, "_page_data_for_urls", lambda urls, **kw: {u: pages[u] for u in urls})
    ellis._enrich_ellis_deadlines([c])
    assert c.type == "winter school" and c.location == "NOBIS, Brunico/Bruneck"
    assert c.deadline == date(2027, 1, 4) and c.fee_eur == 650
    assert c.evidence_sources["deadline_evidence"] == c.evidence_sources["fee_evidence"] == official
    assert c.deadline_evidence == c.fee_evidence and "January 24" not in c.deadline_evidence
    assert ellis._deadline_with_year("Virtual participation €200 Registration until January 24, 2027", c.start_date) is None


@pytest.mark.parametrize(("housing", "status"), [
    ("Accommodation at OIST will be provided.", "offered"),
    ("Accommodation at OIST will be provided to selected participants.", "conditional"),
    ("Accommodation at OIST will be provided for a fee.", "conditional"),
    ("Accommodation at OIST will not be provided.", "conditional"),
    ("Limited grants are available. Accommodation at OIST will be provided.", "conditional"),
])
def test_oist_distinguishes_guaranteed_housing_from_conditional_travel(housing, status):
    c = course("")
    c.funding_available = True
    c.funding_evidence = housing + " Travel funding is subject to availability."
    c.funding_scope = "OIST provides accommodation. Travel support depends on remaining funds and is announced with admissions decisions."
    terms = financial_terms(c)
    assert terms.support_status == status
    assert terms.travel_support == "conditional"
    if status == "offered":
        assert terms.accommodation == "covered"
