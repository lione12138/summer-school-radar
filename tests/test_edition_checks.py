"""A reviewed checklist item belongs to one call and cannot establish an award."""
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from research_school_radar.application_brief import application_brief
from research_school_radar.application_conditions import application_conditions
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.detail_content import edition_sections
from research_school_radar.extract import sample_candidate
from research_school_radar.guide_selection import WORLDWIDE, select_guides
from research_school_radar.linked_tracks import split_tracks
from research_school_radar.review import apply_overrides, load_overrides
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_evidence import _official_evidence
from research_school_radar.site_filters import INTERNATIONAL_ROUTES, filter_values
from test_application_tracks import URL, page
from test_linked_tracks import DAY, landing
from test_track_scope import FORM_WITH_SCOPE, QUOTE


@pytest.fixture
def today():
    with evaluation_date(date(2026, 12, 30)):
        yield


def reviewed(name, starts, deadline, portal, *, eligibility=""):
    rules = load_overrides(Path("data/overrides.yml"))
    rule = next(r for r in rules if name in r.get("url", "") and r.get("edition_year") == 2027)
    url = rule["url"]
    c = replace(sample_candidate({}), source_layer="1", source_url=url, registry_id=url,
                identity_key=rule.get("identity_key", ""), application_link=portal, eligibility=eligibility,
                start_date=date.fromisoformat(starts), end_date=date(2027, 9, 9), deadline=date.fromisoformat(deadline),
                deadline_status="open", evidence_sources={"application_link": url}, evidence_excerpts={})
    apply_overrides([c], rules)
    return candidate_from_mapping(candidate_to_dict(c))


@pytest.fixture
def astro(today):
    return reviewed("announcing-2027-astrotech", "2027-06-21", "2027-02-05", "https://uc-isee.org/astrotech/")


def test_separate_portal_keeps_scope_and_new_applicant_instructions(astro):
    values = filter_values(astro)
    notes = {r["key"]: r for r in application_brief(astro)}
    assert values["access"] == "us_study_or_work" and values["access"] in INTERNATIONAL_ROUTES
    assert "或工作" in notes["access"]["zh"] and "not required" in notes["access"]["en"]
    assert "问卷" in notes["references"]["zh"] and "New participants only" in notes["references"]["en"]
    assert "unofficial transcripts" in notes["documents"]["en"]
    assert all(notes[k]["url"] == "https://uc-isee.org/how-to-apply/" for k in ("references", "documents", "access"))
    assert not ({"applicant_scope", "application_materials", "application_references"} & _official_evidence(astro).keys())
    assert "worldwide" not in values["access"]


@pytest.mark.parametrize("changes", [
    dict(source_layer="discovery", discovery_verified=True), dict(source_layer="2"),
    dict(identity_key="other:2027"), dict(start_date=date(2027, 6, 22)),
    dict(deadline=date(2027, 2, 6)), dict(application_link="https://uc-isee.org/other/"),
    dict(registry_id="https://other.org/"), dict(evidence_sources={}), dict(source_conflicts=["conflict"]),
])
def test_stale_dates_other_programmes_and_unverified_links_are_not_reused(astro, changes):
    other = replace(astro, **changes)
    assert not edition_sections(other)
    assert not application_conditions(other).access
    assert not ({"documents", "references"} & {r["key"] for r in application_brief(other)})


@pytest.mark.parametrize("changes", [
    dict(source_url="https://uc-isee.org/other/"), dict(source_url="https://uc-isee.org.evil.example/how-to-apply/"),
    dict(source_url="https://person@uc-isee.org/how-to-apply/"), dict(source_url="http://uc-isee.org/how-to-apply/"),
    dict(text_zh="缺少详情"), dict(text="Cookie settings\n\nNavigation"), dict(check="worldwide"), dict(check="pay"),
])
def test_unsafe_or_unsupported_reviewed_tag_has_no_effect(astro, changes):
    other = replace(astro, detail_sections=[dict(astro.detail_sections[0], **changes)])
    assert not edition_sections(other)
    assert not application_conditions(other).access


def test_reviewed_note_cannot_override_an_explicit_rule_or_compete_with_another_note(astro):
    assert not application_conditions(replace(astro, detail_sections=astro.detail_sections * 2)).access
    assert filter_values(replace(astro, eligibility="Applicants must be US citizens."))["access"] == "us_status"


def test_desy_institution_limit_preserves_the_english_and_study_conditions(today):
    row = reviewed("summerstudents.desy.de", "2027-07-20", "2027-01-31", "")
    notes = {r["key"]: r for r in application_brief(row)}
    assert set(notes) >= {"access", "english", "study"}
    assert filter_values(row)["access"] == "university_exclusion"
    assert "university_exclusion" not in INTERNATIONAL_ROUTES
    assert notes["access"]["url"] == "https://summerstudents.desy.de/conditions/"
    assert "与国籍无关" in notes["access"]["zh"]


def test_meal_limit_requires_existing_support_and_the_same_call(today):
    row = reviewed("perimeterinstitute.ca", "2027-06-14", "2027-01-17", "")
    row = replace(row, end_date=date(2027, 6, 25), duration_days=12)
    notes = {r["key"]: r for r in application_brief(row)}
    assert filter_values(row)["access"] == "unconfirmed"
    assert "2028" in notes["study"]["zh"] and "周末" in notes["meals"]["zh"]
    assert notes["meals"]["url"].endswith("/frequently-asked-questions")
    other = replace(row, funding_scope="", funding_evidence="", funding_available=None, funding_type=[])
    assert not any(r["key"] == "meals" for r in application_brief(other))
    assert not any("周末" in r["zh"] for r in application_brief(replace(row, deadline=date(2027, 1, 18))))


def test_audited_named_country_exception_reaches_only_the_right_guide_and_filter():
    with evaluation_date(DAY):
        target, sibling = split_tracks(landing(), page(FORM_WITH_SCOPE), {})
        assert not application_conditions(target).access and "track_scope" not in _official_evidence(target)
        target, sibling = (replace(c, discovery_verified=True) for c in (target, sibling))
        proof = _official_evidence(target)
        assert proof["track_scope"]["text"] == QUOTE
        assert filter_values(target)["access"] == "worldwide"
        assert "worldwide" not in filter_values(sibling)["access"]
        assert "track_scope" not in _official_evidence(sibling)
        assert next(r["url"] for r in application_brief(target) if r["key"] == "access") == URL
        row = dict(eligibility=target.eligibility, official_url=URL, access_flags=["worldwide"], countries=[],
                   type="school", application_status="open", source_url=target.source_url, funding_tier="funded",
                   application_deadline=target.deadline.isoformat(), primary_topics=[], start_date="2028-07-04")
        assert WORLDWIDE in select_guides(row, proof, DAY.isoformat())
        proof.pop("track_scope")
        assert not application_conditions(target, proof).access
        assert WORLDWIDE not in select_guides(row, proof, DAY.isoformat())
