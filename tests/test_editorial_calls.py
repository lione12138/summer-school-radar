"""Edition-scoped application notes, independent of the latest scanner snapshot."""
from copy import deepcopy
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from research_school_radar.ai_home import merge_ai_for_homepage
from research_school_radar.application_brief import application_brief
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.detail_content import edition_sections, session_schedule
from research_school_radar.extract import sample_candidate
from research_school_radar.models import ProgrammeSession
from research_school_radar.review import apply_overrides, load_overrides
from research_school_radar.run_date import evaluation_date


IHES = "ihes-algebraic-geometry-local-systems:2027"
WARSAW = "warsaw-enhance-climate:2027"
FORM = "https://indico.math.cnrs.fr/event/17679/registrations/1712/"


@pytest.fixture(scope="module")
def rules():
    return {r["identity_key"]: r for r in load_overrides(Path("data/overrides.yml"))
            if r.get("identity_key") and "detail_sections" in r.get("fields", {})}


@pytest.fixture
def call():
    with evaluation_date(date(2027, 1, 3)):
        sample = sample_candidate({})

        def make(rule, *, days=11, flexible=False):
            section = rule["fields"]["detail_sections"][0]
            timing, _, quote = section["starts"].partition(": ")
            start = None if quote else date.fromisoformat(timing)
            return replace(
                sample, source_layer="1", identity_key=rule["identity_key"],
                source_url=rule["url"], registry_id=rule["url"], application_link=section["portal"],
                evidence_sources={"application_link": rule["url"]}, deadline_status="open",
                deadline=date.fromisoformat(section["closes"]), start_date=start,
                end_date=start + timedelta(days=days - 1) if start else None,
                duration_days=days, duration_evidence=quote, flexible_research_dates=flexible,
            )

        yield make


def _instructions(candidate):
    return {r["key"]: r["url"] for r in application_brief(candidate, {})
            if r["key"] in {"documents", "references"}}


@pytest.mark.parametrize("identity,blocks,days", [
    ("riken-cbs-summer:2027", [
        ("Plan A: Internship Course", (6, 8), (8, 5)),
        ("Plan B: Lecture Course", (7, 5), (7, 9)),
    ], 59),
    ("pisa-flow-cytometry:2027", [
        ("Session 1", (7, 12), (7, 15)), ("Session 2", (7, 19), (7, 22)),
    ], 4),
    ("bgu-summer-archaeology:2027", [
        ("First session", (7, 17), (7, 29)), ("Second session", (7, 31), (8, 12)),
    ], 13),
])
def test_session_notes_require_the_full_verified_timetable(rules, call, identity, blocks, days):
    rule = rules[identity]
    c = call(rule)
    explicit = identity.startswith("riken")
    origin = c.application_link if explicit else c.source_url
    c.sessions = [ProgrammeSession(name, date(2027, *start), date(2027, *end), c.deadline if explicit else None)
                  for name, start, end in blocks]
    c.end_date = max(s.end_date for s in c.sessions)
    c.duration_days = days
    c.evidence_sources = dict.fromkeys(("start_date", "end_date", "sessions", "duration_days"), c.source_url)
    c.evidence_sources.update(deadline=origin, application_link=origin)
    c, = apply_overrides([c], [rule])
    c = candidate_from_mapping(candidate_to_dict(c))
    assert len(edition_sections(c)) == len(rule["fields"]["detail_sections"])
    assert _instructions(c) == ({"documents": origin, "references": origin} if explicit else {"documents": origin})
    first, last = c.sessions
    for change in (
        {"sessions": []}, {"sessions": [first]}, {"sessions": [first, last, last]},
        {"sessions": [first, replace(last, name="Other")]},
        {"sessions": [first, replace(last, start_date=last.start_date + timedelta(days=1))]},
        {"source_layer": "discovery"}, {"registry_id": ""}, {"identity_key": ""},
        {"application_link": origin + "/changed/"}, {"deadline": c.deadline - timedelta(days=1)},
        {"duration_days": days + 1}, {"end_date": c.end_date + timedelta(days=1)},
        {"evidence_sources": {**c.evidence_sources, "sessions": "https://other.edu/"}},
        {"source_conflicts": ["deadline"]},
    ):
        changed = replace(c, **change)
        assert not edition_sections(changed), change
        assert not _instructions(changed), change
    for value in (None, "", 0):
        assert not edition_sections(replace(c, detail_sections=[{**c.detail_sections[0], "session_schedule": value}]))
    # Even a matching annotation cannot turn distinct cutoffs into a single call.
    mixed = replace(c, sessions=[first, replace(last, application_deadline=c.deadline - timedelta(days=1))])
    mixed.detail_sections = [{**s, "session_schedule": session_schedule(mixed)} for s in c.detail_sections]
    assert not edition_sections(mixed)


def test_ihes_independent_form_requires_the_current_review(rules, call):
    rule = rules[IHES]
    candidate, = apply_overrides([call(rule)], [rule])
    assert _instructions(candidate) == {"documents": FORM, "references": FORM}
    assert candidate.application_link == rule["url"]
    assert candidate.reviewed_form == (rule["url"], FORM)

    payload = candidate_to_dict(candidate)
    assert "reviewed_form" not in payload
    restored = candidate_from_mapping({**payload, "reviewed_form": candidate.reviewed_form})
    assert restored.reviewed_form is None
    assert restored.detail_sections and not _instructions(restored)
    restored, = apply_overrides([restored], [rule])
    assert _instructions(restored) == _instructions(candidate)
    without_review = {k: v for k, v in rule.items() if k != "reviewed_form"}
    restored, = apply_overrides([restored], [without_review])
    assert not _instructions(restored)


def test_model_output_cannot_approve_an_independent_form(rules, call):
    rule = rules[IHES]
    candidate = replace(call(rule), location="", detail_sections=rule["fields"]["detail_sections"])
    field = {"value": "Paris, France", "evidence_ids": ["E1"], "resolved_evidence_texts": ["Paris, France"]}
    form = (candidate.source_url, FORM)
    item = {
        "page_url": candidate.source_url, "reviewed_form": form,
        "llm_extraction": {"location": field, "reviewed_form": {**field, "value": form}},
    }
    display, = merge_ai_for_homepage([candidate], [item], {"preferred_topics": ["mathematics"]})
    assert display.location == "Paris, France"  # The advisory item did match.
    assert display.reviewed_form is None
    assert not _instructions(display)


def test_ihes_review_does_not_cover_another_form_or_another_call(rules, call):
    rule = rules[IHES]
    candidate, = apply_overrides([call(rule)], [rule])
    changed = [{**s, "source_url": FORM.replace("/1712/", "/1713/")} for s in candidate.detail_sections]
    assert not edition_sections(replace(candidate, detail_sections=changed))
    assert not _instructions(replace(candidate, registry_id=""))
    assert not _instructions(replace(candidate, evidence_sources={}))
    assert not _instructions(replace(candidate, source_layer="discovery", discovery_verified=True))
    assert not _instructions(replace(candidate, source_url=candidate.source_url + "other/"))
    assert not _instructions(replace(candidate, start_date=date(2027, 7, 6)))
    assert not _instructions(replace(candidate, deadline=date(2027, 2, 27)))
    assert not _instructions(replace(candidate, identity_key="another:2027"))


def test_slideroom_keeps_the_exact_program_route_and_the_school_as_source(rules, call):
    rule = deepcopy(rules[WARSAW])
    portal = "https://school-iqc.slideroom.com/#/permalink/program/91021"
    for item in rule["fields"]["detail_sections"]:
        item["portal"] = portal
    row, = apply_overrides([call(rule)], [rule])
    assert _instructions(row) == {"documents": rule["url"]}
    assert not edition_sections(replace(row, application_link=portal + "2"))
    assert not edition_sections(replace(row, evidence_sources={"application_link": portal}))
    assert not edition_sections(replace(row, registry_id="other"))
    assert not edition_sections(replace(row, source_layer="discovery", discovery_verified=True))
    assert not edition_sections(replace(row, detail_sections=[
        {**s, "source_url": portal} for s in row.detail_sections
    ]))
    for invalid in (portal + "?next=other", portal + "/edit", portal.replace("91021", "abc"),
                    portal.replace(".com/", ".com.example.org/"), portal.replace("https:", "http:"),
                    portal.replace("/#", "/?id=2#"), portal.replace("/#", "/path#")):
        notes = [{**s, "portal": invalid} for s in row.detail_sections]
        assert not edition_sections(replace(row, application_link=invalid, detail_sections=notes))


def test_warsaw_accepts_only_the_reviewed_form_query(rules, call):
    rule = rules[WARSAW]
    candidate, = apply_overrides([call(rule)], [rule])
    portal = candidate.application_link
    assert "?id=" in portal and portal.endswith("&route=shorturl")
    assert _instructions(candidate) == {"documents": rule["url"]}
    assert not edition_sections(replace(candidate, application_link=portal.replace("?id=", "?id=other")))
    assert not edition_sections(replace(candidate, evidence_sources={}))
    assert not edition_sections(replace(candidate, registry_id=""))
    # Even a matching stored portal cannot authorize redirect or ambiguous parameters.
    for invalid in (portal + "&next=https://example.org", portal + "&id=other", portal + "#fragment",
                    portal.replace("/pages/", "/pages%2F"), portal.replace("shorturl", "redirect")):
        sections = [{**s, "portal": invalid} for s in candidate.detail_sections]
        assert not edition_sections(replace(candidate, application_link=invalid, detail_sections=sections))


@pytest.mark.parametrize(("identity", "days", "flexible"), [
    ("fribourg-bioinspired-uri:2027", 56, True),
    ("hzdr-summer-student:2027", 56, True),
    ("nus-computing-sri:2027", 70, False),
])
def test_undated_notes_follow_the_exact_duration_and_call(rules, call, identity, days, flexible):
    rule = rules[identity]
    original = call(rule, days=days, flexible=flexible)
    candidate, = apply_overrides([deepcopy(original)], [rule])
    assert candidate.start_date is candidate.end_date is None
    assert candidate.title_zh == rule["fields"]["title_zh"]
    assert len(edition_sections(candidate)) == len(rule["fields"]["detail_sections"])
    assert _instructions(candidate) == {s["check"]: s["source_url"] for s in candidate.detail_sections
                                        if s["check"] in {"documents", "references"}}
    for change in (
        {"identity_key": "other:2027"}, {"source_url": original.source_url + "other"},
        {"application_link": original.application_link + "other"}, {"registry_id": ""},
        {"deadline": original.deadline + timedelta(days=1)}, {"end_date": date(2027, 8, 1)},
        {"duration_days": days + 1}, {"flexible_research_dates": not flexible},
        {"duration_evidence": original.duration_evidence + " (updated)"}, {"duration_evidence": ""},
    ):
        # Reject changes both on first application and after notes were attached.
        fresh, = apply_overrides([replace(original, **change)], [rule])
        assert not fresh.detail_sections, change
        assert not edition_sections(replace(candidate, **change)), change
    assert not edition_sections(replace(candidate, start_date=date(2027, 6, 1)))


def test_no_start_date_does_not_authorize_general_edits_or_exclusion(rules, call):
    rule = rules["nus-computing-sri:2027"]
    original = call(rule, days=70)
    fixed = replace(original, start_date=date(2027, 5, 12))
    assert apply_overrides([deepcopy(fixed)], [rule]) == [fixed]
    for override in (
        {**rule, "note": "This should not be appended to the summary"},
        {**rule, "fields": {"title_zh": "new title"}},
        {**rule, "fields": {**rule["fields"], "fee_eur": 0}},
        {**rule, "status": "exclude"},
        {**rule, "edition_year": 2028},
    ):
        candidate, = apply_overrides([deepcopy(original)], [override])
        assert candidate == original
