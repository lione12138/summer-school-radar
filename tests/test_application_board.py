from dataclasses import replace
from datetime import date, timedelta

import pytest

from research_school_radar.application_board import board_notes
from research_school_radar.extract import sample_candidate


def programme(quote, **changes):
    start = date(2027, 6, 1)
    base = replace(sample_candidate({}), start_date=start, end_date=start + timedelta(days=69),
                   duration_days=70, sessions=[], source_layer="1", fee="", fee_eur=None, fee_evidence="",
                   funding_available=True, funding_type=["stipend", "housing"], type="summer_research_programme",
                   funding_scope=quote, funding_evidence=quote, evidence_excerpts={})
    return replace(base, **changes)


WEEKLY = ("Students receive $500 weekly stipend, $150 weekly for food, up to $300 in travel expenses "
          "to and from Boston, and lodging in the ABC dorms. For the 10-week program REU students will "
          "be paid a stipend of $5,000 and will be given an additional $1,500 to cover food costs.")
MEAL_CARD = "Participants will receive: A $6,300 stipend. Housing + $700 meal card at The University of Example."
ACCOMMODATION = ("Each SURF position is full time (40 hours/week maximum) and provides a total stipend "
                 "of $7,000 over a 10-week period and a $3,000 housing allowance.")


def test_weekly_and_total_food_allowance_are_one_benefit():
    notes = board_notes(programme(WEEKLY), WEEKLY)
    assert "宿舍" in notes["accommodation"][1]
    en, zh = notes["meals"]
    assert "$150" in en and "$1,500" in en and "共" in zh
    assert "$500" not in en and "$5,000" not in zh and "免费" not in zh
    for bad in (WEEKLY.replace("$1,500", "$1,600"), WEEKLY.replace("$500", "$510")):
        assert not board_notes(programme(bad), bad)


@pytest.mark.parametrize(("quote", "key", "includes", "excludes"), [
    (MEAL_CARD, "meals", "餐卡 $700", "$6,300"),
    (ACCOMMODATION, "accommodation", "住宿补贴 $3,000", "$7,000"),
    ("Our REU program includes a stipend and food allowance of $7,800, as well as reasonable travel "
     "expenses to/from Madison.", "meals", "餐补", "$7,800"),
    ("Accepted students receive a $5,000 payment, free housing, and reimbursement for round-trip "
     "travel expenses. You arrange for your own food and other living expenses.", "meals", "自行安排", "免费"),
    ("Admitted students will be provided hotel accommodation, all lunches and a social dinner. "
     "Other dinners and travel expenses to and from Turin will not be covered.", "meals", "其余晚餐自理", "三餐"),
    ("Costs of dorm accommodations will be reimbursed by EX, contingent upon attendance. Students for "
     "the Summer School are expected to cover the cost of travel. Lunch each day, as well as coffee "
     "and snacks at breaks, will be provided during the Summer School, along with at least one dinner "
     "during the Summer School.", "accommodation", "出席", "免费"),
    ("We offer up to 10 fully funded scholarships, covering accommodation and travel expenses.",
     "accommodation", "最多 10", "保证"),
    ("Selected participants receive: A summer research stipend of $6,000. On-campus housing for "
     "the duration of the program. Meal support. Travel assistance of up to $600.",
     "meals", "获选", "$600"),
    ("Waived fees of tuition, registration and on-campus housing", "accommodation", "校内住宿费", "餐食"),
])
def test_separate_offers_limits_and_self_paid_items(quote, key, includes, excludes):
    en, zh = board_notes(programme(quote), quote)[key]
    assert en and includes in zh and excludes not in zh


@pytest.mark.parametrize("quote", [
    "Living expenses are included in the stipend.",
    "A $9,000 stipend may be used for a meal plan or accommodation.",
    "On-campus housing may be available for eligible students only.",
    "Room and board are not covered.",
    "Track A: free housing. Track B: $800 housing allowance.",
    MEAL_CARD + " Only for citizens.",
    "Summer 2026. " + MEAL_CARD,
    "Not offered. " + MEAL_CARD,
    "Check the official website for meal assistance.",
])
def test_no_inference_from_unbounded_fragments(quote):
    assert not board_notes(programme(quote), quote)


@pytest.mark.parametrize("changes", [
    {"funding_available": None}, {"funding_available": False},
    {"funding_scope": "Only funded participants receive this package."},
    {"funding_evidence": "Funding details will be announced."},
    {"evidence_excerpts": {"funding": "Meal card for staff only."}},
    {"start_date": None}, {"duration_days": 10},
    {"source_layer": "discovery", "discovery_verified": False},
])
def test_no_override_of_different_scope_evidence_or_edition(changes):
    assert not board_notes(programme(MEAL_CARD, **changes), MEAL_CARD)


def test_meal_allowance_has_no_inferred_amount_and_room_does_not_add_to_fee():
    quote = ("Students will receive a total $5,600 stipend for the 10-week program duration. "
             "Students will be housed on campus at no cost and provided with a weekly stipend for food.")
    notes = board_notes(programme(quote), quote)
    assert notes["meals"] == ("Weekly food allowance", "提供每周餐补")
    assert "免费校内住宿" in notes["accommodation"][1]
    quote = "Accommodation, meals, and transportation from Prague are provided at no additional cost."
    notes = board_notes(programme(quote, fee="Non-refundable registration fee", fee_eur=30), quote)
    assert all("无需另付费" in zh for en, zh in notes.values())
    assert len(notes) == 2
