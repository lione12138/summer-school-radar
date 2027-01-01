"""Course prices must agree across checklist and card without changing the audited facts."""
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_fees import fee_note
from research_school_radar.extract import sample_candidate
from research_school_radar.financial_normalization import financial_terms, student_prices
from research_school_radar.localization import financial_summary_zh
from research_school_radar.record_audit import reviewed_facts
from research_school_radar.run_date import evaluation_date


@pytest.fixture
def school():
    with evaluation_date(date(2027, 1, 1)):
        return replace(sample_candidate({}), start_date=date(2027, 7, 5), end_date=date(2027, 7, 10),
                       deadline=date(2027, 1, 15), funding_available=None, funding_scope="", funding_type=[],
                       funding_evidence="", evidence_sources={}, evidence_excerpts={})


@pytest.mark.parametrize("direct", [True, False])
def test_registration_support_never_replaces_a_rate(school, direct):
    url = "https://www.embl.org/about/info/course-and-conference-office/events/abc27-01/"
    quote = "Academia €550 PhD Student €550 Industry €1050"
    prefix = ("Limited financial assistance is provided by the EMBL Advanced Training Centre Corporate "
              "Partnership Programme and EMBO in the form of ")
    grant = prefix + ("registration fee waivers , travel grants and childcare grants ." if direct else
                      "travel grants, childcare grants , and accessibility grants. Your place in the meeting is only "
                      "confirmed by paying the registration fee, which is mandatory even when receiving a fee waiver.")
    row = replace(school, source_layer="1", source_url=url, application_link=url,
                  registry_id=url if direct else "https://www.embl.org/events/",
                  fee="€550" if direct else quote, fee_eur=550, fee_evidence=quote, funding_evidence=grant,
                  evidence_sources={"fee": url, "funding_evidence": url} if direct else {},
                  funding_scope=grant if direct else "", funding_available=True,
                  funding_type=["travel grant", "fee waiver", "childcare grant" if direct else "financial support"])
    before = reviewed_facts(row)
    en, zh = fee_note(row, financial_terms(row), quote)
    assert zh == "学术人员 €550 · 博士生 €550 · 企业人员 €1050"
    assert row.financial_summary.startswith(en) and financial_summary_zh(row).startswith(zh)
    assert "名额有限" in financial_summary_zh(row)
    assert ("先缴费" in financial_summary_zh(row)) == (not direct)
    assert before == reviewed_facts(row)
    for patch in ({"fee_eur": 450}, {"funding_evidence": grant + " In 2026 only."}, {"source_conflicts": ["fee"]},
                  {"evidence_sources": {"fee": "https://other.example.edu/"}}):
        assert not student_prices(replace(row, **patch))


@pytest.mark.parametrize("fee,amount,quote,zh", [
    ("EUR 50 for Master’s students / EUR 80 for all other participants", 80,
     "Registration Fees Master’s students: €50 All other participants: €80", "硕士生 €50 · 其他参加者 €80"),
    ("External participants — without accommodation €900 / External participants — with accommodation €2,000 / "
     "Students of the Example University Free", 900,
     "Participant Participation fee Students of the Example University Free External participants — without "
     "accommodation €900 External participants — with accommodation* €2,000 *The accommodation package additionally "
     "includes housing, from July 4 to July 11, 2027 . Fee eligibility is subject to proof of status, "
     "such as a certificate of enrolment or valid student card.", "校外人员不含住宿 €900，含住宿 €2,000 · Example University 学生凭在读证明免参与费"),
])
def test_discovered_rates_require_verified_fee_evidence(school, fee, amount, quote, zh):
    url = "https://example.edu/application/"
    row = replace(school, source_layer="discovery", source_url="https://example.edu/", application_link=url,
                  discovery_verified=True, fee=fee, fee_eur=amount, fee_evidence=quote,
                  evidence_sources=dict.fromkeys(("fee", "fee_eur", "fee_evidence"), url), evidence_excerpts={"fee": quote})
    assert financial_summary_zh(row) == zh
    assert fee_note(row, financial_terms(row), quote) == (row.financial_summary, zh)
    for patch in ({"discovery_verified": False}, {"funding_scope": "conditional"}, {"fee_eur": 1},
                  {"evidence_excerpts": {"fee": quote + " Until 2026."}}, {"evidence_sources": {}}):
        assert not student_prices(replace(row, **patch))
