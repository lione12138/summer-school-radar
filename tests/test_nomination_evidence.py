from dataclasses import replace
from datetime import date

import pytest

from research_school_radar import collector_north_america as collector
from research_school_radar.application_brief import application_brief
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.models import Source
from research_school_radar.nomination_evidence import _LEGACY_NOTICE
from research_school_radar.record_audit import (
    RecordAuditConfig, build_evidence_packet, record_context, reviewed_facts,
)
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_evidence import eligibility_source_url, verified_nomination_source
from test_north_america_sources import payload
from test_structured_evidence import CALL, SCHEDULE, TERMS


CDN = "https://slmath-production-assets.sfo3.digitaloceanspaces.com"
FLYER = CDN + "/ckeditor_assets/attachments/4417/Flyer_Summer_Graduate_Schools_2028.pdf"
NOTICE = FLYER + "#page=1"
SOURCE = Source("Registered catalogue", collector.SLMATH_URL, "1", "global", "school", collector="slmath")


def _collect(monkeypatch, flyer=FLYER, *, year=2028, schedule=SCHEDULE):
    records = payload()
    for event in records["upcoming"]["results"]:
        if event["event_type"] != "SummerSchool":
            continue
        for field in ("from", "to"):
            event[field] = event[field].replace("2027", str(year))
    tab = {"results": [{"field_name": "description_tab_content", "value": TERMS + f'<a href="{flyer}">PDF</a>'}]}
    call = CALL.replace("2027", str(year)).replace("2026", str(year - 1))
    pages = [call, schedule.replace("2027", str(year))]
    monkeypatch.setattr(collector, "_json", lambda url, cache: records if url == collector.SLMATH_API else tab)
    monkeypatch.setattr(collector, "fetch_pdf_pages", lambda url, **kwargs: pages)
    with evaluation_date(date(year, 1, 1)):
        rows, errors = collector.slmath({}, source=SOURCE)
    assert not errors
    return rows


def _without_chain(row):
    return replace(row, **{
        name: {k: v for k, v in getattr(row, name).items() if not k.startswith("nomination_")}
        for name in ("evidence_excerpts", "evidence_sources")
    })


def test_menu_links_only_the_edition_in_the_pdf_and_keeps_audit_input_stable(monkeypatch):
    other, row = _collect(monkeypatch)
    assert "nomination_menu" not in other.evidence_sources
    assert not verified_nomination_source(other, NOTICE)
    assert verified_nomination_source(row, NOTICE)
    assert eligibility_source_url(row) == NOTICE
    restored = candidate_from_mapping(candidate_to_dict(row))
    assert eligibility_source_url(restored) == NOTICE
    with evaluation_date(date(2028, 1, 1)):
        linked = [note for note in application_brief(restored) if note["url"] == NOTICE]
        assert [note["key"] for note in linked] == ["access", "cost"]
        assert (linked[0]["en"], linked[0]["zh"]) == ("Nomination required", "须获得提名")
        assert "For funded students" in linked[1]["en"] and "only partly covered" in linked[1]["en"]
        assert "获资助的学生" in linked[1]["zh"] and "只补助一部分" in linked[1]["zh"]
        for changed in (_without_chain(restored), replace(restored, funding_available=False),
                        replace(restored, evidence_sources={**restored.evidence_sources, "funding_type": FLYER})):
            assert not any(note["key"] == "cost" for note in application_brief(changed))
    assert reviewed_facts(restored) == reviewed_facts(row) == reviewed_facts(_collect(monkeypatch)[1])
    plain = _without_chain(row)
    assert eligibility_source_url(plain) == collector.SLMATH_URL
    assert record_context(row) == record_context(plain)
    assert build_evidence_packet(row, [], [], RecordAuditConfig()) == build_evidence_packet(
        plain, [], [], RecordAuditConfig()
    )


def test_sponsor_and_department_routes_require_the_complete_dated_notice(monkeypatch):
    _, row = _collect(monkeypatch)
    row.eligibility = (
        "Graduate students from SLMath Academic Sponsoring Institutions or from the Department "
        "of Mathematics of any U.S. institution are eligible to be nominated. " + row.deadline_evidence
    )

    def access(candidate):
        with evaluation_date(date(2028, 1, 1)):
            return next((note for note in application_brief(candidate) if note["key"] == "access"), {})

    note = access(row)
    assert note["url"] == NOTICE
    assert "or in a US mathematics department" in note["en"]
    assert "Director of Graduate Studies" in note["en"]
    assert "或美国院校数学系" in note["zh"] and "负责人提名" in note["zh"]
    other = replace(row, eligibility=row.eligibility.replace("any U.S.", "a partner"))
    assert access(other)["en"] == "Nomination required"
    for changed in (_without_chain(row), replace(row, deadline=date(2028, 2, 2)),
                    replace(row, source_conflicts=["conflicting eligibility"])):
        assert "SLMath" not in access(changed).get("en", "")


def test_legacy_record_accepts_only_reviewed_notice_and_complete_provenance(monkeypatch):
    _, row = _collect(monkeypatch, _LEGACY_NOTICE.removesuffix("#page=1"), year=2027)
    plain = _without_chain(row)
    assert eligibility_source_url(plain) == _LEGACY_NOTICE
    del plain.evidence_sources["funding_scope"]
    assert eligibility_source_url(plain) == collector.SLMATH_URL
    del row.evidence_sources["nomination_notice"]
    assert eligibility_source_url(row) == collector.SLMATH_URL


@pytest.mark.parametrize("changes", [
    {"registry_id": "other"}, {"source_layer": "discovery"}, {"source_url": "https://other.edu/summer-schools"},
    {"identity_key": "other:school:2"},
    {"organizer": "Other"}, {"title": "Another school"}, {"start_date": date(2028, 6, 2)},
    {"deadline": date(2028, 2, 2)}, {"application_opens": date(2027, 12, 8)},
    {"opening_evidence": "Applications open."}, {"eligibility": "No nomination needed."},
])
def test_edited_school_or_window_cannot_reuse_notice(monkeypatch, changes):
    row = replace(_collect(monkeypatch)[1], **changes)
    assert not verified_nomination_source(row, NOTICE)
    assert eligibility_source_url(row) == row.source_url


@pytest.mark.parametrize("field", [
    "title", "end_date", "mode", "deadline", "eligibility", "nomination_menu", "nomination_listing", "nomination_notice",
])
def test_altered_provenance_rejects_even_the_original_pdf(monkeypatch, field):
    _, row = _collect(monkeypatch)
    row.evidence_sources[field] = "https://unrelated.edu/other"
    assert not verified_nomination_source(row, NOTICE)
    assert eligibility_source_url(row) == collector.SLMATH_URL


@pytest.mark.parametrize("url", [
    NOTICE.replace("https://", "http://"), NOTICE.replace(CDN, CDN + ".other.edu"),
    NOTICE.replace(CDN, CDN + "@other.edu"), NOTICE.replace(CDN, CDN + ":8080"),
    NOTICE.replace("2028.pdf", "2027.pdf"), NOTICE.replace("#page=1", "#page=2"),
    NOTICE.replace("#page=1", "?redirect=other#page=1"), NOTICE.replace("4417/", "4417/../"),
    NOTICE.replace("ckeditor_assets", "uploads"), NOTICE.replace("Summer_Graduate_Schools", "Other"),
])
def test_redirects_unrelated_uploads_and_wrong_cohorts_are_rejected(monkeypatch, url):
    _, row = _collect(monkeypatch)
    row.evidence_sources = {k: url if v == NOTICE else v for k, v in row.evidence_sources.items()}
    assert not verified_nomination_source(row, url)
    assert eligibility_source_url(row) == collector.SLMATH_URL
