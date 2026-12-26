from datetime import date

import pytest

from research_school_radar.discovery_content import discovery_overrides
from research_school_radar.extract import extract_candidate
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source


DAY = date(2026, 12, 26)
PROFILE = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1}}}
HOST = ("The winter school will be hosted by University of Bergen, a research university. "
        "Situated in Bergen, the university has a long tradition. "
        "Participants will have the opportunity to explore Bergen.")
STAY = ("The registration fee includes: Lunches; Accommodation during the winter school "
        "(shared dormitory rooms), check-in: 18 January 2027, check-out: 30 January 2027.")
PRICES = "Early Registration: 180 Euro (Deadline: 1 January 2027) Late Registration: 1200 Euro (Deadline: 7 January 2027)"


def _page(host=HOST, stay=STAY, prices=PRICES, extra=""):
    src = Source("Discovery", "https://example.edu/research", "discovery", "global", "search_result")
    text = (f"Climate Winter School 2027. {host} Application deadline: December 31, 2026. "
            f"Winter school: January 19 – January 30, 2027. {stay} {prices} {extra}")
    return Page(src.url, "Climate Winter School 2027", text, "", src, DAY)


def test_registration_stay_corroborates_city_and_not_the_teaching_start():
    row = extract_candidate(_page(), PROFILE, as_of=DAY)
    assert row.location == "Bergen" and row.mode == "in-person"
    assert row.mode_evidence == STAY
    assert row.start_date == date(2027, 1, 19) and row.duration_days == 12
    assert row.deadline == date(2026, 12, 31)
    assert row.fee_evidence == PRICES and row.fee_eur == 1200
    assert [(o.amount, o.conditions) for o in financial_terms(row).fee_options] == [
        (180, "early registration"), (1200, "late registration"),
    ]
    assert not row.funding_available


def test_selective_support_does_not_discount_the_registration_price():
    subsidy = "Financial support from sponsors helps maintain participation costs at an accessible level."
    offer = ("Subject to available resources, additional support may be offered to selected applicants "
             "with limited institutional funding, with priority given to participants from partner institutions.")
    row = extract_candidate(_page(extra=f"{subsidy} {offer}"), PROFILE, as_of=DAY)
    assert row.funding_evidence == row.funding_scope == offer
    assert financial_terms(row).support_status == "conditional"
    assert row.fee_eur == 1200
    assert not extract_candidate(_page(extra=subsidy), PROFILE, as_of=DAY).funding_available


def test_may_dates_and_cancellation_terms_are_not_conditions_on_the_room_or_ticket():
    page = _page(extra="Cancellation policy: participants may be eligible for a refund.")
    page.text = ("2027 EURO Research Network. " + page.text.replace("January", "May")
                 .replace("Winter school:", "Early registration deadline: May 1, 2027. Winter school:"))
    row = extract_candidate(page, PROFILE, as_of=DAY)
    assert row.mode == "in-person" and row.location == "Bergen"
    assert row.fee_eur == 1200 and row.fee_evidence in page.text


@pytest.mark.parametrize("changes", [
    {"stay": ""},
    {"stay": STAY.replace("Accommodation", "Optional accommodation")},
    {"stay": STAY.replace("shared", "for lecturers only, shared")},
    {"stay": STAY.replace("18 January", "21 January")},
    {"stay": STAY.replace("30 January", "29 January")},
    {"stay": STAY.replace("2027", "2026")},
    {"host": HOST.replace("explore Bergen", "explore Oslo")},
    {"host": HOST.split("Situated")[0]},
    {"extra": "Remote participation is possible."},
    {"extra": "Classes run online."},
    {"extra": "The school uses a hybrid format."},
    {"extra": "Accommodation is optional."},
    {"extra": "Check-in: 8 February 2027."},
    {"extra": "School dates: January 22 – January 24, 2027."},
])
def test_host_or_room_alone_cannot_establish_a_physical_school(changes):
    fields = discovery_overrides(_page(**changes))
    assert "location" not in fields and "mode" not in fields


@pytest.mark.parametrize("prices", [
    PRICES.replace("1200 Euro", "1200 USD"),
    PRICES.replace("7 January", "21 January"),
    PRICES.replace("1 January", "9 January"),
    PRICES.replace("2027", "2026"),
    PRICES.replace("180 Euro", "180 Euro for members only"),
    "Reduced fees for members only: " + PRICES,
    PRICES + " for eligible students only.",
    PRICES + " " + PRICES,
    "Late registration deadline: January 8, 2027. " + PRICES,
])
def test_ambiguous_ticket_conditions_do_not_produce_a_general_rate(prices):
    row = extract_candidate(_page(prices=prices), PROFILE, as_of=DAY)
    assert row.fee_eur is None and not row.fee
    assert row.source_conflicts
