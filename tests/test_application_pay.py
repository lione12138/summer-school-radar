from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from research_school_radar.application_brief import application_brief
from research_school_radar.application_pay import payment_note
from research_school_radar.extract import sample_candidate
from research_school_radar.localization import financial_summary_zh
from research_school_radar.publication_batch import finalize_publication, policy_signature
from research_school_radar.record_audit import reviewed_facts
from research_school_radar.review import apply_overrides, load_overrides
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_public_api import public_api_payload


SCHOOL = "https://training.example.edu/school"
AWARD = SCHOOL + "/funding"
WEEKLY = "Compensation : stipend provided ($700 per week, for 10 weeks), travel expense covered"
RANGE = "Students will receive a fellowship stipend ($15k - $20k) to cover living expenses and travel."
HOURLY = "Stipend $18.00/hr currently Duration 10 weeks: June 1, 2027- August 6, 2027."
TOTAL = ("Stipend Each participant will receive 675 dollars per week during the 8-weeks summer program, "
         "that is, $5,400 for the period of the program.")
SGD = ("Selected students receive an SRI scholarship of SGD 500 per week, totalling SGD 5,000 "
       "for the full programme, subject to compliance with programme requirements.")


@pytest.fixture
def school():
    with evaluation_date(date(2026, 12, 30)):
        yield replace(
            sample_candidate({}), source_layer="1", source_url=SCHOOL, application_link=SCHOOL, funding_available=True,
            funding_evidence=WEEKLY, funding_scope="", funding_type=["stipend"], fee="", fee_eur=None, fee_evidence="",
            deadline=date(2027, 3, 1), deadline_status="open", start_date=date(2027, 6, 1), duration_days=67,
            end_date=date(2027, 8, 6), evidence_sources={"funding": AWARD},
        )


@pytest.mark.parametrize(("quote", "en", "zh"), [
    (WEEKLY, "$700 per week for 10 weeks", "每周 $700，共 10 周"),
    (RANGE, "$15,000–$20,000", "津贴 $15,000–$20,000"),
    (HOURLY, "$18.00 per hour", "时薪 $18.00"),
    ("Participants receive a stipend of $5,000.", "$5,000 stipend", "津贴 $5,000"),
    ("A stipend of $ 7 ,000 in addition to travel, air-conditioned campus dorm housing and full meal plan.",
     "$7,000 stipend", "津贴 $7,000"),
    ("Stipend: Participants who complete the program will receive a taxable stipend of $6000.",
     "Taxable stipend of $6000 on completion", "完成项目后发放 $6000，须纳税"),
    ("Our REU program includes a stipend and food allowance of $7,800, as well as reasonable travel expenses "
     "to/from Madison.", "combined $7,800", "津贴与餐补合计 $7,800"),
    ("Compensation Successful candidates will receive $12.50 per hour (based on 37.5 hour work week) "
     "for the duration of the program", "$12.50 per hour", "按每周 37.5 小时计"),
    ("Funding A $4,000 stipend will be paid in two equal installments, on June 30 and July 30, 2027.",
     "$4,000 in two equal payments", "各发一半"),
    ("Scholarship 180,000 yen will be provided to Amgen Scholars.", "JPY 180,000", "180,000 日元"),
    ("Participants will receive: A $6,300 stipend. Housing + $700 meal card at The University of Texas at Austin.",
     "$6,300 stipend", "津贴 $6,300"),
])
def test_same_payment_on_card_api_and_linked_checklist(school, quote, en, zh):
    item = replace(school, funding_evidence=quote)
    assert en in item.financial_summary and zh in financial_summary_zh(item)
    record, = public_api_payload([item])["opportunities"]
    row, = [r for r in record["application_brief"] if r["key"] == "pay"]
    assert (row["en"], row["zh"]) == payment_note(item)
    # The card starts with the complete pay terms. Housing, meals or travel can follow.
    for lang, key in (("en", "financial_summary"), ("zh", "financial_summary_zh")):
        assert record[key] == row[lang] or record[key].startswith(row[lang] + " · ")
    assert row["url"] == AWARD
    doc = BeautifulSoup(render_opportunity_detail(item), "html.parser")
    assert doc.select_one('[data-check="pay"] a')["href"] == AWARD
    assert doc.select_one("#evidence-funding blockquote").get_text(strip=True) == quote


@pytest.mark.parametrize("quote", [
    WEEKLY.replace("10 weeks", "6 weeks"), HOURLY.replace("August 6", "August 7"),
    WEEKLY + " Partial funding only.", "A stipend of $5,000 may be available.",
    "Participants receive a stipend of $500 per week for up to two weeks if selected.",
    "In 2026, participants received $4,000. In 2027 participants receive a stipend of $5,000.",
    "A grant of $3,000 will be paid directly to vendors for each research project.",
    "Travel support is up to $800.", "Participants receive a stipend of $7,50.",
    "Participants receive a stipend of $15k.", RANGE.replace("$20k", "$10k"),
    "Funding A $4,000 stipend will be paid in two equal installments, on July 31 and June 31, 2027.",
    "Funding A $4,000 stipend will be paid in two equal installments, on June 30 and July 30, 2026.",
    "Stipend: $6000 for the full programme or $3000 for a shorter project.",
])
def test_no_first_number_or_unqualified_payment(school, quote):
    item = replace(school, funding_evidence=quote)
    assert payment_note(item) is None
    assert "$" not in item.financial_summary
    assert not any(r["key"] == "pay" for r in application_brief(item))


@pytest.mark.parametrize("changes", [
    {"funding_scope": "Only students who receive an award are paid."}, {"funding_available": None},
    {"fee": "EUR 30"}, {"funding_type": ["travel grant"]}, {"evidence_excerpts": {"funding": "A different amount"}},
    {"evidence_sources": {"funding": "https://other.example.org/award"}},
    {"evidence_sources": {"funding": "http://training.example.edu/award"}},
    {"source_layer": "discovery", "discovery_verified": False}, {"source_conflicts": ["funding"]},
])
def test_payment_cannot_override_provenance_or_an_uncertain_scope(school, changes):
    item = replace(school, **changes)
    assert payment_note(item) is None
    assert "pay" not in {r["key"] for r in application_brief(item)}


def test_weekly_and_total_are_one_award_and_must_agree(school):
    item = replace(school, funding_evidence=TOTAL, duration_days=55, end_date=school.start_date + timedelta(days=54))
    assert payment_note(item)[1] == "每周 $675 · 8 周共 $5,400"
    assert payment_note(replace(item, funding_evidence=TOTAL.replace("5,400", "6,000"))) is None
    grant = replace(school, funding_evidence=SGD, funding_type=["scholarship"], duration_days=70,
                    start_date=None, end_date=None)
    assert payment_note(grant)[1] == "须满足项目要求 · 奖学金每周 SGD 500，全程共 SGD 5,000"
    assert payment_note(replace(grant, duration_days=63)) is None


def test_travel_paid_from_stipend_and_eligibility_specific_board(school):
    checks = {r["key"]: r for r in application_brief(replace(school, funding_evidence=RANGE))}
    assert checks["travel"]["en"] == "Paid from the fellowship stipend"
    offer = ("SURI is a rewarding 10-week in-person program, offering a $6,500 stipend for visiting students "
             "as well a travel, on-campus housing and meal card. For UT Austin students, the program offers "
             "an additional $7,500 stipend that does not include housing and meals.")
    checks = {r["key"]: r for r in application_brief(replace(school, funding_evidence=offer))}
    assert checks["pay"]["zh"] == "外校学生 $6,500 · UT Austin 学生 $7,500"
    assert all("仅外校" in checks[k]["zh"] for k in ("accommodation", "meals"))
    partial = replace(school, funding_evidence=offer.split(" For UT Austin")[0])
    assert payment_note(partial) is None


def test_kent_uses_the_portal_window_not_the_later_department_date(school):
    original = replace(school, identity_key="kent-mathematical-sciences-reu:2027",
                       source_url="https://www.kent.edu/math/research-experiences-undergraduates",
                       deadline=date(2027, 2, 13), funding_evidence="Awards and Scholarships · Search",
                       mode="hybrid", evidence_sources={})
    profile = {}
    proof = {"policy": policy_signature(profile), "approved": [reviewed_facts(original)]}
    overrides = load_overrides(Path("data/overrides.yml"))
    corrected, = apply_overrides([replace(original)], overrides)
    assert corrected.deadline == date(2027, 2, 12) and corrected.mode == "in-person"
    assert corrected.application_link == "https://etap.nsf.gov/award/8301/opportunity/12269"
    assert corrected.evidence_sources["deadline_evidence"] == corrected.application_link
    checks = {r["key"]: r for r in application_brief(corrected)}
    assert checks["references"]["url"] == corrected.application_link
    assert checks["references"]["zh"] == "2 封推荐信"
    assert checks["pay"]["url"] == corrected.source_url and "合计 $5,600" in checks["pay"]["zh"]
    assert checks["travel"]["zh"] == "最高 $400"
    assert checks["accommodation"]["zh"] == "免费校内住宿"
    assert not finalize_publication([corrected], profile, previous=proof).visible
    later = replace(original, identity_key="kent-mathematical-sciences-reu:2028", start_date=date(2028, 6, 1))
    assert apply_overrides([later], overrides)[0].funding_evidence == original.funding_evidence
