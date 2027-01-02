"""Bilingual payment notes must preserve limits and exceptions."""
import pytest

from research_school_radar.decision_costs import cost_note


@pytest.mark.parametrize(("excerpt", "en", "zh"), [
    ("The school covers local expenses and partial travel expenses for accepted students.",
     "For funded students", "获资助的学生"),
    ("Participation is free. Participants must cover their own travel and housing.",
     "unless you have confirmed funding", "自行承担"),
    ("Students are responsible for arranging their own housing.", "Arrange", "自行安排"),
    ("Participants are responsible for independently organising their travel and accommodation.",
     "Check the total cost", "核算两项总费用"),
    ("Please note that weekend accommodation and meals are not included .", "weekend", "周末"),
    ("The registration fee is 500 Kč and is non-refundable", "non-refundable", "不退"),
    ("Tuition fees are non-refundable.", "non-refundable", "学费"),
    ("Accommodation and travel are not included in the registration fee.", "exclude", "不含"),
    ("Housing is not provided.", "does not provide", "不提供"),
    ("Accommodation is not included in the registration fee.", "excludes", "不含"),
    ("Please note that the fee does not include housing.", "excludes", "不含"),
    ("Limited funds are available for travel and local expenses.", "limited", "有限"),
    ("The grant does not cover travel expenses or course readings.", "travel", "指定读物"),
    ("The participation fee does not include insurance. Students must arrange their own travel and health insurance.",
     "health", "医疗保险"),
    ("Students and postdocs from domestic UNI-EX partner institutions may receive travel support.",
     "domestic UNI-EX", "境内 UNI-EX"),
    ("Each participant will receive reimbursement for up to €1,500 for travel expenses to and from the programme.",
     "€1,500", "€1,500"),
    ("The total stipend is $8000, and each student will be eligible to receive up to $900 in travel expense "
     "reimbursement. Housing is included.", "capped at $900", "上限为 $900"),
    ("Your place in the course is only confirmed by paying the registration fee, "
     "which is mandatory even when receiving a fee waiver.", "even if", "即使"),
    ("Participants are not provided with reimbursement for travel nor do they typically receive a meal plan.",
     "generally", "通常"),
    ("Travel grants and registration fee waivers are allocated on the basis of the quality of the submitted abstract.",
     "abstract quality", "摘要质量"),
    ("Costs of dorm accommodations will be reimbursed by XYZ, contingent upon attendance. "
     "Students are expected to cover the cost of travel.", "attendance", "出席"),
    ("Travel to and from City, CA, is not covered by the program and is the responsibility of the student.",
     "round trip", "往返"),
    ("Participants are responsible for covering their own travel and accommodation costs, "
     "with our recommendation to apply for an Erasmus mobility grant from your university.", "Erasmus", "获批后"),
    ("Students must cover their own lodging and food costs for the last 1.5 weeks when back in City, GA.",
     "final 1.5 weeks", "最后 1.5 周"),
    ("Participants must cover their own accommodation and food costs for the last 3 days.", "3 days", "3 天"),
    ("Participants are responsible for their own: Travel and transportation costs Accommodation "
     "Other dinners and personal expenses Visa application fees, where applicable.", "any visa", "可能"),
])
def test_cost_note_preserves_scope(excerpt, en, zh):
    english, chinese = cost_note(excerpt)
    assert en in english and zh in chinese
    assert len(english) <= 175 and len(chinese) <= 90


def test_local_tax_and_dinner_have_distinct_units_and_precision():
    text = ("It does not include: lunches, travel cost to reach the venue, accommodation and the local "
            "tourist tax (7€/person/each day), the social dinner (which is around 45€).")
    en, zh = cost_note(text)
    assert "€7 per person per day" in en and "about €45" in en
    assert "每人每天 €7" in zh and "约 €45" in zh
    assert not cost_note(text.replace("each day", "week"))
    assert not cost_note(text.split("around")[0])


@pytest.mark.parametrize("excerpt", [
    "", "Housing is not provided to local students.", "Travel grants may cover €400–800.",
    "Participants cover their own travel and lodging only if they arrive early.",
    "Accommodation is not included in the course fee unless assistance is granted.",
    "Last year, tuition fees were non-refundable.", "Full refund available. Tuition fees are non-refundable.",
    "Your registration fee is non-refundable after 12 March.", "Registration fee is non-refundable except for illness.",
    "For international students. Participants must cover their own travel and housing.",
    "Weekend housing and meals are not included. This applies only to families.",
    "Participants cover their own travel and accommodation. Travel will be reimbursed.",
    "Travel to a weekend trip is not covered.", "Only one of the two expenses may be reimbursed.",
    "Tuition fees are non-refundable for online attendees.", "Housing is not provided.<script>test</script>",
    "Participants are responsible for covering their own travel and accommodation costs, with our recommendation",
    "Students must cover their own lodging and food costs for the last 1.5 weeks when back",
    "Travel reimbursements up to $500 for flights and $300 for driving are provided.",
    "Each student will be eligible to receive up to $1,00 in travel expense reimbursement.",
    "Each student will be eligible to receive up to $900 in travel expense reimbursement for flights.",
    "Each student will be eligible to receive up to $900 in travel expense reimbursement. Up to $300 for driving.",
    "Students and postdocs from domestic UNI-EX partner institutions may receive travel support if nominated.",
    "Please note that the fee does not include housing for family members.",
    "Limited funds are available for travel and local expenses only for presenters.",
])
def test_cost_note_ignores_ambiguous_or_incomplete_terms(excerpt):
    assert cost_note(excerpt) is None
