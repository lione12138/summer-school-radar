from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_travel import travel_note
from research_school_radar.extract import sample_candidate
from research_school_radar.run_date import evaluation_date


@pytest.fixture(scope="module")
def school():
    with evaluation_date(date(2026, 12, 29)):
        return replace(sample_candidate({}), funding_available=True, funding_scope="")


def note(school, quote, **fields):
    return travel_note(replace(school, funding_evidence=quote, **fields), quote)


IMU = ("Only participants from developing countries (as defined by the IMU classification ) are eligible for funding. "
       "When you apply, you will be asked for an estimate of the cost of your trip. "
       "Requests in excess of €1,000 will only be considered in exceptional circumstances. "
       "In all cases, partial funding may be granted.")
SPLIT = "Travel reimbursements up to $350 for flights and $250 for those driving personal vehicles to Athens are provided."
CARD = ("Compensation Students will receive a $7,500 stipend and an ORCA card for Seattle-area public transportation "
        "to use during the internship period.")


def test_exceptional_review_threshold_is_not_a_cap_or_a_promised_grant(school):
    en, zh = note(school, IMU)
    assert all(word in en for word in ("IMU", "estimate", "Partial", "over €1,000", "exceptional"))
    assert all(word in zh for word in ("仅限", "估算旅费", "部分", "超过 €1,000", "特殊"))
    assert "最高" not in zh and "up to" not in en
    assert note(school, IMU.replace("developing", "developed")) is None


def test_support_is_not_automatic(school):
    selection = ("Travel grants and registration fee waivers are available for participants. "
                 "Selection of awardees is handled directly by the organizers. EMBO travel grants and registration fee "
                 "waivers are allocated on the basis of the quality of the submitted abstract. Applicants do not need "
                 "to apply separately for these but should indicate on the registration form if they wish to be considered.")
    en, zh = note(school, selection)
    assert "registration form" in en and "摘要质量评选" in zh
    limited = "We offer up to 10 fully funded scholarships, covering accommodation and travel expenses."
    assert "最多 10 个" in note(school, limited)[1]
    hardship = ("Participants, however, will be responsible for covering their travel expenses "
                "(in cases of hardship these can be covered by a limited number of scholarships).")
    assert "自理" in note(school, hardship)[1] and "hardship" in note(school, hardship)[0]
    merit = ("There is no registration fee and limited funds are available for travel and local expenses.")
    assert "不保证" in note(school, merit)[1]


def test_reimbursement_conditions_and_transport_modes_are_distinct(school):
    en, zh = note(school, SPLIT)
    assert "$350 for flights" in en and "$250 for driving" in en
    assert "乘机报销上限 $350" in zh and "私家车" in zh and "$250" in zh
    direct = ("Participants receive up to $1000 for documented travel expenses (direct route from either home or "
              "school to begin the program, and by direct route to home or school at the end of the program).")
    assert all(term in note(school, direct)[1] for term in ("凭证明", "$1000", "直接路线", "住所或学校"))
    assert note(school, SPLIT.replace(" are provided", "")) is None
    assert note(school, SPLIT.replace(" are provided", " are not provided")) is None


def test_transit_card_and_one_direction_do_not_imply_a_return_ticket(school):
    en, zh = note(school, CARD)
    assert "ORCA" in zh and "$7,500" not in en and "往返" not in zh
    outbound = "accommodation, meals, and transportation from Prague are provided at no additional cost."
    assert note(school, outbound) == ("Transport from Prague at no extra cost", "从 Prague 出发的交通无需另付费")
    plane = ("Amgen Scholars’ benefits include a stipend, round-trip air travel to Beijing, paid summer session tuition, "
             "housing, and meal allowance on campus.")
    assert "往返 Beijing" in note(school, plane)[1]
    assert note(school, plane.replace("round-trip", "one-way")) is None


def test_one_time_airfare_requires_both_geography_and_distance(school):
    plane = ("Compensation of $6,000 Free housing provided for those outside of the metro Milwaukee area "
             "Free one-time roundtrip airfare to/from Milwaukee airport to allow students who are located more than "
             "four hours from Milwaukee (and coming from a location in the United States or its territories) "
             "to relocate for the summer to attend the program")
    en, zh = note(school, plane)
    assert "territories" in en and "超过 4 小时" in zh and "一次往返" in zh
    assert note(school, plane.replace("four hours", "five hours")) is None


def test_explicit_self_payment_requires_negative_support_evidence(school):
    own = ("participants are responsible for their own: Travel and transportation costs Accommodation Other dinners "
           "and personal expenses Visa application fees, where applicable. "
           "No scholarships are available to cover these additional costs.")
    assert "自理" in note(school, own, funding_available=False)[1]
    assert note(school, own) is None
    assert note(school, own + " Travel may be reimbursed.", funding_available=False) is None


@pytest.mark.parametrize("quote", [IMU, SPLIT, CARD])
def test_only_attributed_uncontradicted_complete_evidence_counts(school, quote):
    assert travel_note(replace(school, funding_evidence="", funding_scope=quote), quote) is None
    assert note(school, quote, funding_available=False) is None
    assert note(school, quote, funding_scope="Only local residents are eligible.") is None
    assert note(school, quote + " Approval by a sponsor is required.") is None
    assert note(school, "Not offered. " + quote) is None
    assert travel_note(replace(school, funding_evidence=quote), "") is None
