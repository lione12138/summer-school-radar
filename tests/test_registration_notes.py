"""Edition-bound registration evidence must not leak between rates or calls."""
from copy import deepcopy
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_brief import application_brief
from research_school_radar.application_fees import registration_window
from research_school_radar.models import Candidate
from research_school_radar.review import apply_overrides
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_evidence import _official_evidence


ELLIS = "https://ellis.eu/events/ellis-winter-school-at-unit-trento-2027"
PORTAL = "https://elias-ai.eu/event/eliasws2027/"
RATE = "Late registration €650"
WINDOW = RATE + " December 16, 2026 – January 4, 2027"
CRM = "https://www.crm.cat/example-summer-school/"
NOTICE = {
    "url": CRM, "identity_key": "crm-example:2027", "edition_year": 2027,
    "registration_closes": "2027-06-06", "registration_notice": "Registration opens on 1 March 2027.",
}


@pytest.fixture(autouse=True)
def fixed_today():
    with evaluation_date(date(2027, 1, 1)):
        yield


@pytest.fixture
def ellis():
    return Candidate(
        title="ELLIS Winter School at Unit Trento", type="winter school", organizer="ELLIS",
        source_layer="1", registry_id="ellis", region_priority="Europe", location="Brunico, Italy",
        mode="in-person", start_date=date(2027, 1, 25), end_date=date(2027, 1, 29), duration_days=5,
        deadline=date(2027, 1, 4), deadline_status="open", deadline_evidence=WINDOW, fee_evidence=RATE,
        funding_available=None, funding_type=[], funding_evidence="", topic_keywords=[], eligibility="",
        target_level="phd", fee="EUR 650", fee_eur=650, application_link=PORTAL, source_url=ELLIS,
        summary="", recommendation_reason="", risk_points="",
        evidence_sources={key: PORTAL for key in ("fee", "deadline", "fee_evidence", "deadline_evidence")},
    )


@pytest.mark.parametrize("day", [date(2026, 12, 16), date(2027, 1, 1), date(2027, 1, 4)])
def test_ellis_physical_rate_has_two_inclusive_endpoints_and_a_link_to_the_ticket(day, ellis):
    with evaluation_date(day):
        en, zh = registration_window(ellis, _official_evidence(ellis))
        assert en == "Late in-person registration costs €650 through January 4, 2027."
        assert zh == "本阶段线下注册费为 650 欧元，截止日为 2027 年 1 月 4 日。"
        fee, = [row for row in application_brief(ellis) if row["key"] == "fee"]
        assert (fee["en"], fee["zh"], fee["url"]) == (en, zh, PORTAL)


@pytest.mark.parametrize("day", [date(2026, 12, 15), date(2027, 1, 5)])
def test_ellis_does_not_quote_a_future_or_expired_rate(day, ellis):
    with evaluation_date(day):
        assert registration_window(ellis, _official_evidence(ellis)) is None


@pytest.mark.parametrize("edit", [
    {"fee": "EUR 550"}, {"fee_eur": 200}, {"fee_evidence": "Early registration €550"},
    {"deadline_evidence": WINDOW.replace("650", "550")},
    {"deadline_evidence": WINDOW.replace("December", "Friday")}, {"deadline_status": "closed"},
    {"deadline_evidence": WINDOW.replace("December 16, 2026", "January 5, 2027")},
    {"deadline": date(2027, 1, 24)}, {"application_link": PORTAL + "other/"},
    {"mode": "online"}, {"source_layer": "discovery"}, {"registry_id": ""},
    {"source_conflicts": ["Two registration prices"]},
    {"fee": "EUR 200", "fee_eur": 200, "fee_evidence": "Virtual participation €200",
     "deadline_evidence": "Virtual participation €200 Registration until January 24, 2027",
     "deadline": date(2027, 1, 24)},
])
def test_ellis_requires_matching_on_site_terms_from_a_registered_source(ellis, edit):
    row = replace(ellis, **edit)
    assert registration_window(row, _official_evidence(row)) is None


@pytest.mark.parametrize("key", ["fee", "deadline"])
def test_both_the_public_quote_and_its_original_source_must_match(ellis, key):
    evidence = _official_evidence(ellis)
    wrong = replace(ellis, evidence_sources={**ellis.evidence_sources, key + "_evidence": ELLIS})
    assert registration_window(wrong, evidence) is None
    for change in ({"text": "Virtual participation €200"}, {"url": ELLIS}):
        altered = {**evidence, key: {**evidence[key], **change}}
        assert registration_window(ellis, altered) is None


@pytest.fixture
def crm(ellis):
    return replace(
        ellis, title="Example Mathematics Summer School", type="summer school", organizer="CRM",
        source_url=CRM, registry_id=CRM, application_link=CRM, identity_key="crm-example:2027",
        location="Barcelona, Spain", start_date=date(2027, 6, 28), end_date=date(2027, 7, 2),
        fee="EUR 300", fee_eur=300, fee_evidence="Registration fee €300",
        deadline=date(2027, 6, 6), deadline_evidence="Registration deadline: 06/06/2027",
        evidence_sources={"deadline_evidence": CRM},
    )


def test_reviewed_opening_only_postpones_this_edition_and_keeps_prior_evidence(crm):
    expected = replace(
        crm, application_opens=date(2027, 3, 1), deadline_status="not_open",
        opening_evidence=NOTICE["registration_notice"],
        evidence_sources={**crm.evidence_sources, "opening_evidence": CRM},
    )
    assert apply_overrides([crm], [NOTICE]) == [expected]
    assert apply_overrides([crm], [NOTICE]) == [expected]


@pytest.mark.parametrize("edit", [
    {"registration_notice": None}, {"registration_notice": ""},
    {"registration_notice": "Registration may open in March."},
    {"registration_notice": "Registration opens on 30 February 2027."},
    {"registration_notice": "Registration opens on 1 Monday 2027."},
    {"registration_notice": "Registration opens on 1 January 2027."},
    {"registration_notice": "Registration opens on 7 June 2027."},
    {"registration_closes": "2027-04-25"}, {"url": CRM + "different/"},
    {"identity_key": "crm-other:2027"}, {"edition_year": 2028},
])
def test_missing_or_mismatched_notice_cannot_change_an_open_call(crm, edit):
    before = deepcopy(crm)
    rule = {k: v for k, v in {**NOTICE, **edit}.items() if v is not None}
    assert apply_overrides([crm], [rule]) == [before]


@pytest.mark.parametrize("edit", [
    {"deadline_status": "closed"}, {"source_layer": "discovery"}, {"registry_id": "other"},
    {"application_opens": date(2027, 2, 1)}, {"opening_evidence": "Application form opens in February."},
    {"source_conflicts": ["Conflicting dates"]},
])
def test_notice_cannot_reopen_a_call_or_supersede_existing_opening_evidence(crm, edit):
    candidate = replace(crm, **edit)
    before = deepcopy(candidate)
    assert apply_overrides([candidate], [NOTICE]) == [before]
