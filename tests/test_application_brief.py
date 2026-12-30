from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.application_brief import application_brief
from research_school_radar.extract import sample_candidate
from research_school_radar.review import apply_overrides, load_overrides
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_assets import read_static_asset
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_localization import localize_html, read_i18n_contract
from research_school_radar.site_public_api import public_api_payload
from research_school_radar.site_search_checks import GuideChecks
from research_school_radar.site_seo import SITE_URL


HOME = "https://school.example.edu/summer"
FAQ = HOME + "/apply"
AWARD = HOME + "/travel"


@pytest.fixture
def school():
    with evaluation_date(date(2026, 12, 29)):
        yield replace(sample_candidate({}), source_layer="1", source_url=HOME, programme_key="field-school",
                      application_link=FAQ, fee="Free registration", fee_eur=0,
                      fee_evidence="Registration is free but compulsory.", funding_available=True,
                      funding_evidence="The travel support is up to $800.", funding_scope="",
                      eligibility="Applicants must be US citizens or permanent residents.",
                      evidence_sources={"eligibility": FAQ, "fee": HOME, "funding": AWARD,
                                        "application_materials": HOME},
                      evidence_excerpts={"application_materials": "Please submit a CV and two recommendation letters."})


def index(candidate):
    return {note["key"]: note for note in application_brief(candidate)}


def test_checklist_is_attributed_without_assuming_other_costs_are_covered(school):
    rows = index(school)
    assert list(rows) == ["access", "documents", "references", "fee", "travel"]
    assert rows["access"]["url"] == FAQ
    assert rows["fee"]["zh"] == "免注册费" and rows["fee"]["url"] == HOME
    assert rows["travel"]["zh"] == "最高 $800" and rows["travel"]["url"] == AWARD
    assert rows["documents"]["zh"] == "简历" and rows["references"]["zh"] == "2 封推荐信"
    assert rows["documents"]["url"] == rows["references"]["url"] == HOME


@pytest.mark.parametrize("language,tag", [("en", "en"), ("zh", "zh-Hans")])
def test_checklist_matches_localized_api_and_detects_broken_citations(school, language, tag):
    api = public_api_payload([school])
    item = api["opportunities"][0]
    path = item["language_urls"][tag].removeprefix(SITE_URL)
    doc = BeautifulSoup(localize_html(
        render_opportunity_detail(school), language=language, page_path=path.split("/", 1)[1],
        root_prefix="../../", i18n=read_i18n_contract(read_static_asset("js/i18n.js")),
    ), "html.parser")
    assert doc.select_one('.detail-jumps a[href="#application-check"]')
    assert doc.select_one("#evidence-application-materials blockquote")["cite"] == HOME
    checks = GuideChecks()
    checks.observe(path, doc)
    expected = [(r["key"], r["label_zh" if language == "zh" else "label"], r[language], r["url"])
                for r in item["application_brief"]]
    assert checks.checklists[path] == expected and len(expected) == 5
    doc.select_one('#application-check [data-check="fee"] a')["href"] = FAQ
    checks.observe(path, doc)
    assert f"application checklist mismatch: {SITE_URL}{path}" in checks.validate(api)


@pytest.mark.parametrize("status", ["closed", "unknown"])
def test_retired_or_unconfirmed_calls_do_not_prompt_application(school, status):
    item = replace(school, deadline_status=status, deadline=date(2026, 12, 28))
    assert public_api_payload([item])["opportunities"][0]["application_brief"] == []
    assert "application-check" not in render_opportunity_detail(item)


def test_unattributed_inputs_do_not_gain_an_official_link(school):
    wrong = dict.fromkeys(school.evidence_sources, "https://unrelated.example.org/")
    item = replace(school, evidence_sources=wrong)
    assert not index(item)
    assert "evidence-application-materials" not in render_opportunity_detail(item)
    assert not index(replace(school, source_layer="discovery", discovery_verified=False))
    assert "fee" not in index(replace(school, fee_evidence="No registration fee for partner students only."))
    assert "travel" not in index(replace(school, funding_evidence="", funding_scope="Travel is covered."))


def test_discovery_requires_the_same_conditions_in_the_cited_text(school):
    invite = "Open to applicants worldwide."
    year = "You must have completed at least 2 full years of university study by 31 May 2027 and still be enrolled when the program begins."
    item = replace(school, source_layer="discovery", discovery_verified=True,
                   eligibility=invite + " " + year, evidence_sources={"eligibility": FAQ, "eligibility_2": FAQ},
                   evidence_excerpts={"eligibility": invite, "eligibility_2": year})
    notes = index(item)
    assert notes["access"]["url"] == notes["study"]["url"] == FAQ
    assert "全球" in notes["access"]["zh"]
    assert "access" not in index(replace(item, eligibility="Applicants must be US citizens."))
    assert "study" not in index(replace(item, evidence_excerpts={"eligibility": invite}))
    assert "study" not in index(replace(item, evidence_sources={"eligibility": FAQ, "eligibility_2": AWARD}))


def test_worldwide_call_with_separate_award_conditions(school):
    item = replace(school, eligibility="Open to students worldwide.",
                   funding_evidence="Only students from partner universities are eligible for funding.")
    record, = public_api_payload([item])["opportunities"]
    assert record["access_flags"] == ["worldwide"]
    assert record["application_checks"] == ["aid", "documents", "references"]
    assert index(item)["access"]["url"] == FAQ and index(item)["aid"]["url"] == AWARD
    doc = BeautifulSoup(render_opportunity_detail(item), "html.parser")
    assert doc.select_one('#application-check [data-check="aid"] a')["href"] == AWARD
    closed = replace(item, deadline_status="closed", deadline=date(2026, 12, 28))
    archived, = public_api_payload([closed])["opportunities"]
    assert archived["access_flags"] == archived["application_checks"] == archived["application_brief"] == []


def test_competitive_funding_and_split_caps_are_not_flat_awards(school):
    split = "Travel reimbursements up to $350 for flights and $250 for those driving personal vehicles to Athens."
    assert "$350" not in index(replace(school, funding_evidence=split)).get("travel", {}).get("en", "")
    limited = "Travel grants are available for selected participants."
    assert "有条件" in index(replace(school, funding_evidence=limited))["travel"]["zh"]
    different = replace(school, fee="USD 585 for Emerging Participants USD 815 for Established Participants",
                        fee_evidence="USD 585 for Emerging Participants USD 815 for Established Participants",
                        fee_eur=500)
    assert "多档" in index(different)["fee"]["zh"]


def test_constrained_lodging_and_partial_travel_are_not_guarantees(school):
    dorm = ("Costs of dorm accommodations will be reimbursed by IAIFI, contingent upon attendance. "
            "Students for the Summer School are expected to cover the cost of travel.")
    rows = index(replace(school, funding_scope=dorm, funding_evidence=dorm))
    assert "出席" in rows["accommodation"]["zh"]
    assert rows["travel"]["zh"] == "自理"
    hostel = ("Hostel accommodation provided free-of-cost. "
              "Salary of 28,50 Euro per day and at least partial reimbursement of travel costs")
    notes = index(replace(school, funding_evidence=hostel))
    assert notes["accommodation"]["zh"] == "提供免费住宿"
    assert "部分" in notes["travel"]["zh"]
    limited = replace(school, fee="free of charge", fee_evidence="Free of charge for staff only.")
    assert "fee" not in index(limited)


def test_anchorage_editorial_notes_are_edition_bound_and_distinguish_contacts(school):
    overrides = load_overrides(Path("data/overrides.yml"))
    url = next(o["url"] for o in overrides if o.get("identity_key") == "uaa-cold-climate-reu:2027")
    item = replace(school, identity_key="uaa-cold-climate-reu:2027", source_url=url, start_date=date(2027, 5, 24),
                   evidence_sources={}, evidence_excerpts={}, eligibility="")
    later = replace(item, start_date=date(2028, 5, 24))
    apply_overrides([item, later], overrides)
    assert not later.eligibility and not later.detail_sections
    assert "permanent residents" in item.eligibility and "永久居民" in item.eligibility_zh
    assert index(item)["references"]["zh"] == "2 位推荐人的联系方式"
    assert index(item)["documents"]["zh"] == "简历 · 非正式成绩单"


ALL_ADMITTED = (
    "With generous funding from the Heising-Simons Foundation, all applicants selected to participate "
    "in AstroTech will be provided with a fee waiver and substantial financial assistance for travel "
    "and accommodations."
)


def test_support_for_every_admitted_student_is_not_a_full_cost_promise(school):
    school = replace(school, title="AstroTech Summer School", funding_evidence=ALL_ADMITTED,
                     fee="", fee_evidence="", fee_eur=None)
    notes = index(school)
    for key in ("travel", "accommodation"):
        assert notes[key]["url"] == AWARD and "金额未说明" in notes[key]["zh"]
        assert "all admitted" in notes[key]["en"]
    assert "fee" not in notes
    for other in (replace(school, title="Different Program"),
                  replace(school, funding_evidence=ALL_ADMITTED.replace("all applicants", "some applicants")),
                  replace(school, funding_evidence=ALL_ADMITTED + " Travel is limited to domestic flights."),
                  replace(school, funding_scope="For selected fellows only."),
                  replace(school, funding_available=False)):
        assert not any("all admitted" in n["en"] for n in application_brief(other))
