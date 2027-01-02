"""The editor can describe a specific reviewed call without changing its facts."""
from copy import deepcopy
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_brief import application_brief
from research_school_radar.browse_topics import browse_candidate
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.detail_content import edition_sections
from research_school_radar.extract import sample_candidate
from research_school_radar.record_audit import reviewed_facts
from research_school_radar.review import apply_overrides
from research_school_radar.run_date import evaluation_date


@pytest.fixture
def course():
    with evaluation_date(date(2027, 1, 1)):
        yield replace(
            sample_candidate({}), source_url="https://school.example.edu/2027/",
            registry_id="https://school.example.edu/events/", source_layer="1", identity_key="",
            application_link="https://school.example.edu/register/", deadline_status="open",
            start_date=date(2027, 4, 12), end_date=date(2027, 4, 16), duration_days=5,
            deadline=date(2027, 1, 21), deadline_evidence="Apply by January 21, 2027",
            duration_evidence="April 12–16, 2027", topic_keywords=["AI", "artificial intelligence"],
            primary_topics=["AI"], secondary_topics=["artificial intelligence"],
            evidence_sources={}, evidence_excerpts={},
        )


def note(c, **changes):
    section = dict(
        check="documents", heading="Where to apply", heading_zh="申请入口",
        text="Complete the form online.\n\nKeep the confirmation email.",
        text_zh="在线填写报名表。\n\n请保留确认邮件。", source_url=c.source_url,
    )
    section.update(changes)
    return dict(url=c.source_url, edition_year=2027, reviewed_facts=reviewed_facts(c),
                application_notes=[section])


def _short(c, key="places", **changes):
    item = dict(check=key, text="Up to 12 funded places.", text_zh="最多 12 个资助名额。", source_url=c.source_url)
    return {**item, **changes}


def test_application_editing_policy_is_not_a_subject_on_either_display_pass(course):
    c = replace(course, title="Transnational Crime and Justice",
                topic_keywords=["AI", "artificial intelligence", "law"],
                topic_evidence={"AI": "AI tools may be used for language editing.",
                                "artificial intelligence": "Use of Artificial Intelligence and Accuracy of Information"})
    rule = dict(note(c), application_notes=[_short(c)])
    c, = apply_overrides([c], [rule])
    view = browse_candidate(c)
    assert view.topic_keywords == ["criminal justice", "law"]
    assert browse_candidate(view).topic_keywords == view.topic_keywords
    assert [r for r in application_brief(view) if r["key"] == "places"]
    assert "artificial intelligence" in browse_candidate(replace(c, title="AI and Law")).topic_keywords


def test_decision_rows_share_review_but_do_not_change_facets_or_create_long_sections(course):
    from research_school_radar.application_brief import application_checklist

    rule = note(course)
    c, = apply_overrides([deepcopy(course)], [rule])
    original = application_checklist(c)
    raw = candidate_to_dict(c)
    rule["application_notes"].extend([
        _short(course, "history", text="Eight attended in 2025.", text_zh="2025 届有 8 人参加。"),
        _short(course), _short(course, "selection", text="Ranked by project fit.", text_zh="按项目契合度排序。"),
        _short(course, "cost", text="Travel is not covered.", text_zh="交通自理。"),
    ])
    result, = apply_overrides([course], [rule])
    after = application_checklist(result)
    assert after.checks == original.checks and after.benefits == original.benefits
    assert edition_sections(result) == edition_sections(c)
    assert candidate_to_dict(result) == raw
    rows = {row["key"]: row for row in after.rows}
    assert rows["places"]["zh"] == "最多 12 个资助名额。"
    assert rows["history"]["en"] == "Eight attended in 2025."
    assert rows["selection"]["url"] == course.source_url
    assert rows["cost"]["zh"] == "交通自理。"
    assert all(r["key"] != "history" for r in application_brief(replace(result, fee_eur=12345)))
    assert all(r["key"] != "places" for r in application_brief(candidate_from_mapping(raw)))
    assert not application_brief(replace(result, deadline_status="closed"))


@pytest.mark.parametrize("change", [
    {"source_url": "https://other.example/2027/"}, {"source_url": "https://school.example.edu/?key=1"},
    {"text_zh": ""}, {"text_zh": "English"}, {"text": "No\nmultiline"}, {"text": "a" * 176},
    {"text": "<em>Six</em>"}, {"check": "fee"}, {"check": "access"}, {"extra": "not allowed"},
])
def test_short_checklist_notes_fail_closed(course, change):
    rule = note(course)
    rule["application_notes"].append(_short(course, **change))
    assert apply_overrides([course], [rule])[0].reviewed_call is None


def test_scoped_decision_cannot_be_reused_for_another_slideroom_or_another_year(course):
    c = replace(course, identity_key="school:2027", registry_id=course.source_url,
                application_link="https://campus.slideroom.com/#/permalink/program/87",
                evidence_sources={"application_link": course.source_url})
    rule = dict(note(c), application_notes=[_short(c)])
    c, = apply_overrides([c], [rule])
    assert not edition_sections(c)
    assert [r for r in application_brief(c) if r["key"] == "places"]
    for change in (dict(application_link=c.application_link + "9"), dict(identity_key="school:2028")):
        assert apply_overrides([replace(c, **change)], [rule])[0].reviewed_call is None
    for invalid in ([_short(c)] * 2, [_short(c, source_url=c.application_link)]):
        assert apply_overrides([c], [dict(rule, application_notes=invalid)])[0].reviewed_call is None


def test_cost_note_only_fills_an_empty_display_summary(course):
    from research_school_radar.localization import financial_summary_zh
    from research_school_radar.site_components import financial_summary_short

    c = replace(course, fee="", fee_eur=None, fee_evidence="", funding_available=None,
                funding_scope="", funding_evidence="", funding_type=[], financial_note_zh="")
    item = _short(c, "cost", text="The on-site fee is €130.", text_zh="线下参加费 130 欧元。")
    rule = dict(note(c), application_notes=[item])
    c, = apply_overrides([c], [rule])
    assert financial_summary_short(c) == item["text"]
    assert financial_summary_zh(c) == item["text_zh"]
    assert c.fee_eur is None and not c.fee and c.funding_available is None
    for changed in (replace(c, deadline_status="closed"), replace(c, fee_eur=125), replace(c, location="Elsewhere")):
        assert financial_summary_short(changed) != item["text"]
        assert financial_summary_zh(changed) != item["text_zh"]


def test_binding_checks_raw_record_then_normalizes_display_labels(course):
    rule = note(course)
    raw = candidate_to_dict(course)
    c, = apply_overrides([course], [rule])
    assert candidate_to_dict(c) == raw and reviewed_facts(c) == rule["reviewed_facts"]
    display = browse_candidate(c)
    assert display.topic_keywords != c.topic_keywords
    for item in (c, display):
        section, = edition_sections(item)
        section["source_url"] = "https://other.example/"
        row, = [r for r in application_brief(item, {}) if r["key"] == "documents"]
        assert row["url"] == c.source_url and row["zh"] == "在线填写报名表。"
    # The canonical UI copy cannot stand in for the original review at load time.
    assert not edition_sections(apply_overrides([display], [rule])[0])
    assert "reviewed_call" not in raw
    restored = candidate_from_mapping({**raw, "reviewed_call": c.reviewed_call})
    assert not edition_sections(restored)
    assert not edition_sections(apply_overrides([c], [])[0])


def test_changes_withdraw_instructions_before_and_after_binding(course):
    rule = note(course)
    c, = apply_overrides([course], [rule])
    for changes in (
        {"title": "Another school"}, {"source_url": c.source_url + "mirror/"},
        {"deadline": date(2027, 1, 22)}, {"deadline_evidence": "Applications closed"},
        {"fee_eur": 9876}, {"application_link": c.application_link + "other"},
        {"end_date": date(2027, 4, 18)}, {"duration_days": 8}, {"source_conflicts": ["deadline"]},
        {"registry_id": ""}, {"topic_keywords": ["history"]},
    ):
        changed = replace(c, **changes)
        assert not edition_sections(changed), changes
        assert not edition_sections(apply_overrides([changed], [rule])[0])
    for rule_set in ([rule, rule], [{**rule, "edition_year": 2028}], [{**rule, "reviewed_facts": ""}]):
        assert not edition_sections(apply_overrides([deepcopy(c)], rule_set)[0])


def test_only_verified_discovery_and_verified_citations(course):
    c = replace(course, source_layer="discovery", discovery_verified=True, registry_id="",
                application_link="https://application.example.edu/form/")
    rule = note(c, source_url=c.application_link)
    assert not edition_sections(apply_overrides([c], [rule])[0])
    c.evidence_sources = {"application_link": c.application_link}
    rule = note(c, source_url=c.application_link)
    assert edition_sections(apply_overrides([c], [rule])[0])
    c.discovery_verified = False
    assert not edition_sections(c)
    assert not edition_sections(apply_overrides([c], [rule])[0])


def test_annotations_cannot_change_fields_grant_access_or_exclude(course):
    for edit in ({"status": "exclude"}, {"fields": {"fee_eur": 0}}, {"note": "free"}):
        with pytest.raises(ValueError, match="application note"):
            apply_overrides([course], [{**note(course), **edit}])
    for change in ({"check": "us_study_or_work"}, {"check": "meal_credit"},
                   {"source_url": "https://elsewhere.edu/"}, {"text": "Single paragraph"},
                   {"check": "project_costs"}, {"source_url": course.source_url + "?next=other"}):
        assert not edition_sections(apply_overrides([course], [note(course, **change)])[0])
    rule = note(course)
    rule["application_notes"] *= 2
    assert not edition_sections(apply_overrides([course], [rule])[0])


def test_undated_call_requires_the_exact_duration_and_year(course):
    c = replace(course, start_date=None, end_date=None, duration_days=70,
                duration_evidence="Ten weeks", registry_id=course.source_url)
    rule = note(c)
    assert edition_sections(apply_overrides([c], [rule])[0])
    assert not edition_sections(replace(c, duration_evidence="Ten weeks in summer"))
    c.deadline_evidence = "January 21"
    assert not edition_sections(apply_overrides([c], [note(c)])[0])


def test_login_queries_are_only_portal_identifiers(course):
    url = "https://www.ictp-saifr.org/sample2027/"
    portal = "https://sis.ictp-saifr.org/login?redir=/applications/sample2027"
    c = replace(course, source_url=url, application_link=portal)
    assert edition_sections(apply_overrides([c], [note(c)])[0])
    assert not edition_sections(apply_overrides([c], [note(c, source_url=portal)])[0])
    for path in ("other", "../sample2027", "%2F%2Fbad.example", "sample2027&next=/other"):
        wrong = replace(c, application_link=portal.replace("sample2027", path))
        assert not edition_sections(apply_overrides([wrong], [note(wrong)])[0])
    url = "https://www.embl.org/about/info/course-and-conference-office/events/ex27-01/"
    portal = "https://embl.ungerboeck.com/PROD/emc00/register.aspx?aat=" + "a1" * 44
    c = replace(course, source_url=url, registry_id=url, application_link=portal,
                evidence_sources={"application_link": url})
    assert edition_sections(apply_overrides([c], [note(c)])[0])
    for change in ({"application_link": portal + "&redirect=elsewhere"}, {"evidence_sources": {}}):
        wrong = replace(c, **change)
        assert not edition_sections(apply_overrides([wrong], [note(wrong)])[0])
