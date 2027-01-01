from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_fees import fee_note
from research_school_radar.extract import sample_candidate
from research_school_radar.financial_normalization import financial_terms, student_prices
from research_school_radar.localization import financial_summary_zh
from research_school_radar.run_date import evaluation_date


@pytest.fixture(scope="module")
def school():
    with evaluation_date(date(2026, 12, 29)):
        return replace(sample_candidate({}), funding_available=None, funding_type=[], funding_evidence="",
                       funding_scope="", title="6th Example Summer School of Quantitative Finance")


def note(school, fee, eur, evidence=None):
    quote = fee if evidence is None else evidence
    candidate = replace(school, fee=fee, fee_eur=eur, fee_evidence=quote)
    return fee_note(candidate, financial_terms(candidate), quote)


@pytest.fixture
def registered(school):
    url = "https://university.example.edu/course/"
    return replace(
        school, source_layer="1", registry_id=url, source_url=url, deadline=date(2027, 5, 21),
        start_date=date(2027, 5, 31), end_date=date(2027, 6, 4), evidence_excerpts={},
        evidence_sources=dict.fromkeys(("fee", "fee_evidence", "fee_eur", "deadline", "start_date", "end_date",
                                        "funding_available", "funding_evidence", "funding_scope", "funding_type"), url),
    )


def test_partner_prices_need_identical_early_windows_and_amounts(registered):
    fee = ("Early bird until 15 March – 400 Eur Standard fee from 16 March – 450 Eur "
           "Tuition fee for KTU, ECIU , Nordtek or SGroup doctoral students: "
           "Early bird until 15 March – 400 Eur Standard fee from 16 March – 420 Eur")
    row = replace(registered, fee=fee, fee_evidence=fee, fee_eur=450, funding_available=False)
    en, zh = fee_note(row, financial_terms(row), fee)
    assert row.financial_summary == en and financial_summary_zh(row) == zh
    assert "€400 through 15 March" in en and "€450 standard" in en and "€420 for KTU" in en
    assert "3 月 16 日起常规 €450" in zh and "博士生 €420" in zh
    for invalid in (fee.replace("400", "300", 1), fee.replace("15 March", "14 March", 1),
                    fee.replace("16 March", "17 March"), fee.replace("420", "480"), fee + " plus VAT"):
        assert not student_prices(replace(row, fee=invalid, fee_evidence=invalid))
    for change in ({"fee_eur": 400}, {"deadline": date(2027, 3, 2)}, {"source_layer": "discovery"},
                   {"evidence_excerpts": {"fee": "€400"}}, {"source_conflicts": ["fee"]}):
        assert not student_prices(replace(row, **change))


def test_registration_grants_are_separate_from_included_costs(registered):
    fee = ("Registration fee : 550 € The fee covers accommodation and meals during the week, the lectures, "
           "the seminars and the cultural activities. Travel costs are the participants' responsibility.")
    grant = ("This year again, IEHCA will offer several grants covering all or part of the registration fee. "
             "They will be awarded on the basis of scientific quality and the potential of the applications.")
    row = replace(registered, fee=fee, fee_evidence=fee, fee_eur=550, funding_available=True,
                  funding_type=["registration grant"], funding_scope=grant, funding_evidence=grant)
    assert "Competitive grants" in row.financial_summary
    assert financial_summary_zh(row) == "注册费 €550，含食宿，差旅自理 · 可竞争申请全额或部分注册费补助"
    assert fee_note(row, financial_terms(row), fee)[1] == "注册费 €550，含食宿，差旅自理"
    for change in ({"fee_eur": 0}, {"funding_evidence": grant + " In 2025."}, {"fee_evidence": "€550"},
                   {"funding_type": ["travel grant"]}, {"funding_scope": ""},
                   {"evidence_sources": {**row.evidence_sources, "fee": "https://other.example.edu/"}}):
        assert not student_prices(replace(row, **change))


@pytest.mark.parametrize("fee,eur,evidence,expected", [
    ("Registration fee €450", 450, None, ("Registration €450", "注册费 €450")),
    ("The total fee for the programme is €590", 590, None, ("Programme fee €590", "项目费 €590")),
    ("The registration fee is 500 Kč and is non-refundable", None, None,
     ("Registration 500 Kč · Non-refundable", "注册费 500 Kč · 不可退款")),
    ("57,600 JPY", 345.60, "Tuition Fee 57,600 JPY", ("Tuition 57,600 JPY", "学费 57,600 JPY")),
    ("CHF 450", 495, "registration fee for the full week is CHF 450.-.", ("Registration CHF 450", "注册费 CHF 450")),
    ("USD 1,350 includes accommodation, meals, local transport and field visits", 1282.50,
     "USD 1,350 including accommodation, meals, local transport and field visits.", ("USD 1,350", "USD 1,350")),
    ("300€ (Includes morning coffee breaks, a social dinner and a guided tour) 6th Example Summer School",
     300, None, ("300€", "300€")),
    ("Tuition f ees: 750€ Pay fees by Debit/Credit Card or PayPal online using the dedicated Payment Form",
     750, None, ("Tuition 750€", "学费 750€")),
    ("530 Euro", 530, "A contribution of 530 Euro is charged for lodging and meals.",
     ("Lodging and meals 530 Euro", "食宿费 530 Euro")),
    ("€600", 600, "Tuition f ees: 500€ Other costs: 100€ for didactic materials",
     ("Tuition €500 + materials €100", "学费 €500 + 材料费 €100")),
    ("500€ for on campus attendance", 500, "Tuition fees: 500€ for on campus attendance 250€ for online attendance",
     ("On campus €500 · Online €250", "线下 €500 · 线上 €250")),
])
def test_verified_local_rate_and_scope(school, fee, eur, evidence, expected):
    assert note(school, fee, eur, evidence) == expected


def test_free_for_a_specific_group_is_not_free_for_everyone(school):
    audience = "Participation is free of charge for UGA students."
    assert note(school, audience, None) == (
        "Free participation for UGA students · Other rates not stated", "UGA 学生免参与费 · 其他费率未说明",
    )
    assert note(school, "Free registration", 0, "Free registration for partner students only.") is None
    assert note(school, audience, 0) is None
    all_students = "Tuition is covered by the project for all participants, and there is no application fee."
    assert note(school, all_students, 0)[1] == "所有参与者免学费和申请费"
    assert note(school, all_students.replace("all", "some"), 0) is None
    assert note(school, "There is no cost to apply or to attend the tutorial.", 0)[1] == "免申请费和参与费"


def test_competitive_grant_does_not_hide_the_three_published_prices(school):
    url = "https://school.example.org/2027"
    rates = "STUDENTS/POSTDOCS EUR 200 ACADEMIC EUR 300 INDUSTRY EUR 1500"
    quote = ("Travel grants and registration fee waivers are available for participants. "
             "Selection of awardees is handled directly by the organizers. EMBO travel grants and "
             "registration fee waivers are allocated on the basis of the quality of the submitted abstract. "
             "Applicants do not need to apply separately for these but should indicate on the registration form "
             "if they wish to be considered.")
    row = replace(school, fee=rates, fee_eur=200, fee_evidence=rates, source_url=url, registry_id=url,
                  source_layer="1", funding_evidence=quote, funding_available=True,
                  funding_type=["travel grant", "fee waiver"], deadline=date(2027, 1, 15),
                  start_date=date(2027, 4, 12), end_date=date(2027, 4, 16),
                  evidence_sources=dict.fromkeys(("fee", "funding_evidence", "start_date", "end_date", "deadline",
                                                  "funding_available", "funding_type"), url))
    en, zh = fee_note(row, financial_terms(row), rates)
    assert row.financial_summary == en + " · Travel grants and fee waivers depend on abstract quality"
    assert financial_summary_zh(row) == zh + " · 差旅补助与注册费减免按摘要质量评选"
    for patch in (dict(fee_evidence=rates.replace("300", "500")), dict(funding_evidence=quote + " Closed."),
                  dict(source_conflicts=["funding"]), dict(evidence_sources={}), dict(funding_scope="Members only")):
        assert student_prices(replace(row, **patch)) is None
    limited = replace(row, fee="participation is free", fee_evidence="participation is free", fee_eur=0,
                      funding_type=["travel grant"], funding_evidence=(
                          "travel & accommodation grants are available for a limited number of participants in need of "
                          "financial assistance, with a preference given to students residing in low-income and "
                          "lower-middle-income countries."))
    assert "Limited need-based grants" in limited.financial_summary
    assert "名额有限" in financial_summary_zh(limited)
    assert student_prices(replace(limited, funding_evidence=limited.funding_evidence + " Until 2026.")) is None


def test_all_academic_tariffs_must_match_the_quote(school):
    quote = "STUDENTS/POSTDOCS EUR 850, ACADEMIC EUR 1400, INDUSTRY EUR 1800"
    fee = "EUR 850 (students/postdocs); EUR 1400 (academic); EUR 1800 (industry)"
    assert note(school, fee, 850, quote)[1] == "学生及博士后 €850 · 其他学术人员 €1400 · 企业人员 €1800"
    for changed in (quote.replace("1400", "1500"), quote + " for members only", quote.replace("EUR", "USD")):
        assert "多档" in note(school, fee, 850, changed)[1]
    extra = "Academia €550 PhD Student €550 Industry €1050"
    assert note(school, "€550", 550, extra)[1] == "学术人员 €550 · 博士生 €550 · 企业人员 €1050"
    assert note(school, "€550", 550, extra + " excluding VAT") is None


def test_external_housing_options_never_become_free_for_the_named_group(school):
    fee = ("External participants — without accommodation €900 / External participants — with accommodation €2,000 / "
           "Students of the Example University Free")
    quote = ("Participant Participation fee Students of the Example University Free "
             "External participants — without accommodation €900 External participants — with accommodation* €2,000 "
             "*The accommodation package additionally includes housing, from July 4 to July 11, 2027 . "
             "Fee eligibility is subject to proof of status, such as a certificate of enrolment or valid student card.")
    en, zh = note(school, fee, 900, quote)
    assert "with proof of status" in en
    assert zh == "校外人员不含住宿 €900，含住宿 €2,000 · Example University 学生凭在读证明免参与费"
    assert "多档" in note(school, fee, 900, quote.replace("Example", "Other"))[1]
    assert "多档" in note(school, fee, 900, quote.replace("€2,000", "€2,500"))[1]


def test_group_session_and_date_conditions_are_preserved(school):
    fee = "$950 per participant for one session $1,830 per participant for both sessions"
    assert note(school, fee, 902.50)[1] == "每人单期 $950，两期合计 $1,830"
    quote = ("Participation fee (without accommodation) is 60 € for participants who are currently living in "
             "Low GDP Countries* and 155 € for participants from High GDP countries.")
    groups = ("Participation fee (without accommodation) is EUR 60 for participants who are currently living in "
              "Low GDP Countries* / EUR 155 for participants from High GDP countries")
    zh = note(school, groups, 155, quote)[1]
    assert all(text in zh for text in ("现居低 GDP", "来自高 GDP", "不含住宿", "EUR 60", "EUR 155"))
    early = "EUR 900 early registration / EUR 1200 late registration"
    rates = "Early Registration: 900 Euro (Deadline: 1 May 2027) Late Registration: 1200 Euro (Deadline: 21 May 2027)"
    event = replace(school, start_date=date(2027, 7, 1))
    assert note(event, early, 1200, rates)[1] == "早鸟注册 €900 · 晚期注册 €1200"
    assert "多档" in note(event, early, 1200, rates.replace("1 May", "1 August"))[1]


@pytest.mark.parametrize("fee,eur,evidence", [
    ("€450", 450, "Registration fee €450 for students only"),
    ("€450", 450, "A grant of €450"),
    ("€450", 450, "Registration fee USD 450"),
    ("€450", 450, "Registration fee €550"),
    ("€450", 400, "Registration fee €450"),
    ("€450", 450, "Registration fee €450 subject to change"),
    ("€450", 450, "Application fee €450"),
    ("€450", 450, ""),
    ("€450", 450, "Tuition fees: 450€ Other costs: 100€ for didactic materials"),
    ("Tuition f ees: 250€ IMPORTANT NOTICE: PhD students and postdoctoral researchers from the universitie", 250, None),
    ("The course fee is fully covered by the projects", None, None),
    ("USD 500", 0, "Registration fee USD 500"),
    ("Registration fee €450 (provisional)", 450, None),
])
def test_do_not_imply_an_unverified_price(school, fee, eur, evidence):
    assert note(school, fee, eur, evidence) is None


def test_conflicting_excerpt_cannot_inherit_the_fee(school):
    candidate = replace(school, fee="€450", fee_eur=450, fee_evidence="Registration fee €450 for students only")
    assert fee_note(candidate, financial_terms(candidate), "Registration fee €450") is None
