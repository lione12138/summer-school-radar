"""A departmental nomination has its own information and submission route."""
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_brief import application_brief
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.collector_north_america import SLMATH_URL
from research_school_radar.nomination_evidence import _LEGACY_NOTICE
from research_school_radar.nomination_instructions import nomination_instructions
from research_school_radar.record_audit import reviewed_facts
from research_school_radar.run_date import evaluation_date
from test_nomination_evidence import _collect, _without_chain


@pytest.fixture
def nominated(monkeypatch):
    with evaluation_date(date(2027, 1, 1)):
        _, row = _collect(monkeypatch, _LEGACY_NOTICE.removesuffix("#page=1"), year=2027)
        row.eligibility = (
            "Graduate students from SLMath Academic Sponsoring Institutions or from the Department "
            "of Mathematics of any U.S. institution are eligible to be nominated. " + row.deadline_evidence
        )
        row.evidence_excerpts["funding_scope"] += (
            " Graduate students must be nominated by their Director of Graduate Studies."
        )
        yield row


def test_ranked_nomination_is_by_the_department(nominated):
    row = candidate_from_mapping(candidate_to_dict(nominated))
    before = reviewed_facts(row)
    en, zh, url = nomination_instructions(row)
    assert url == SLMATH_URL and url != _LEGACY_NOTICE
    assert "name, email and chosen summer school" in en and "ranked list online by 1 February 2027" in en
    assert "姓名、联系邮箱和拟参加的暑校名称" in zh and "排序后的提名名单" in zh and "候补" in zh
    notes = application_brief(row)
    assert [n["key"] for n in notes if n["key"] in ("access", "documents", "references")] == ["access", "documents"]
    access, = (n for n in notes if n["key"] == "access")
    form, = (n for n in notes if n["key"] == "documents")
    assert access["url"] == _LEGACY_NOTICE and "Director of Graduate Studies" in access["en"]
    assert (form["en"], form["zh"], form["url"]) == (en, zh, url)
    assert reviewed_facts(row) == before


def test_only_the_reviewed_menu_notice_and_listing_support_the_form(nominated, monkeypatch):
    assert not nomination_instructions(_without_chain(nominated))
    for key in ("nomination_menu", "nomination_notice", "nomination_listing", "funding_scope", "eligibility"):
        sources = {**nominated.evidence_sources, key: "https://another.example.edu/"}
        assert not nomination_instructions(replace(nominated, evidence_sources=sources))
    for key in ("nomination_listing", "funding_scope"):
        quotes = {**nominated.evidence_excerpts, key: "Other conditions."}
        assert not nomination_instructions(replace(nominated, evidence_excerpts=quotes))
    for changes in (
        {"deadline_status": "closed"}, {"deadline": date(2027, 2, 2)}, {"application_opens": date(2026, 12, 1)},
        {"source_conflicts": ["deadline"]}, {"application_link": "https://www.slmath.org/other"},
        {"title": "Another course"}, {"source_layer": "discovery"},
    ):
        assert not nomination_instructions(replace(nominated, **changes))
    _, future = _collect(monkeypatch)
    assert not nomination_instructions(future)
