from copy import deepcopy
from datetime import date

import pytest

from research_school_radar.extract import _clean_title, sample_candidate
from research_school_radar.models import ProgrammeSession
from research_school_radar.programme_catalog import (
    build_programme_catalog, edition_identity, programme_identity, programme_lookup,
)


def alps(*, year=2027, explicit=False, url="https://old.example.org/alps"):
    candidate = sample_candidate({})
    candidate.title = f"ALPS {year} — Advanced Language Processing Winter School"
    candidate.organizer = "LIG (Université Grenoble Alpes) and NAVER Labs Europe"
    candidate.location = "Aussois, France"
    candidate.source_url = candidate.application_link = url
    candidate.start_date = date(year, 3, 28)
    candidate.end_date = date(year, 4, 2)
    candidate.deadline = date(year - 1, 10, 11)
    candidate.deadline_status = "closed"
    candidate.duration_days = 6
    if explicit:
        candidate.programme_key = "alps-language-processing"
        candidate.identity_key = f"alps-language-processing:{year}"
    return candidate


def _long_title_migration():
    old, new = alps(), alps(explicit=True)
    old.title += (" in partnership with the Association of Research Institutes in Applied Linguistics "
                  "and the International Network for Language Processing")
    new.title = _clean_title(old.title)
    new.location = old.location.replace(", ", "/")
    assert new.title.endswith("...")
    return old, new


def test_clipped_official_title_keeps_the_old_alias_even_after_a_duplicate_was_retained():
    old, new = _long_title_migration()
    previous = build_programme_catalog([old])
    retained = deepcopy(previous)
    retained["programmes"].extend(build_programme_catalog([new])["programmes"])
    for candidates, history in (([new], previous), ([], retained), ([new], retained)):
        result = build_programme_catalog(candidates, history)
        record, = result["programmes"]
        edition, = record["editions"]
        assert record["id"] == new.programme_key and edition["id"] == new.identity_key
        assert edition["identity_aliases"] == [edition_identity(old)]
        assert programme_lookup(result)[edition_identity(old)] is record


@pytest.mark.parametrize("field,value", [
    ("location", "Lyon, France"), ("location", ""), ("source_url", "https://example.org/other"),
    ("deadline", date(2026, 10, 12)), ("organizer", "New host"), ("end_date", date(2027, 4, 1)),
    ("title", "ALPS 2027 — Advanced Language Processing..."),
    ("sessions", [ProgrammeSession("Track A", date(2027, 3, 28), date(2027, 3, 29))]),
])
def test_shared_registration_page_and_partial_title_cannot_merge_different_calls(field, value):
    old, new = _long_title_migration()
    setattr(new, field, value)
    result = build_programme_catalog([new], build_programme_catalog([old]))
    assert len(result["programmes"]) == 2


def test_url_and_identity_migration_retains_history_and_lookup_aliases():
    old, prior_year = alps(), alps(year=2026)
    previous = build_programme_catalog([old, prior_year])
    untouched = deepcopy(previous)
    current = alps(explicit=True, url="https://lig-alps.imag.fr/")

    catalog = build_programme_catalog([current], previous)

    assert previous == untouched
    assert len(catalog["programmes"]) == 1
    programme = catalog["programmes"][0]
    assert programme["id"] == current.programme_key
    assert programme["edition_count"] == 2
    assert {item["start_date"] for item in programme["editions"]} == {"2026-03-28", "2027-03-28"}
    lookup = programme_lookup(catalog)
    assert lookup[edition_identity(old)] is lookup[edition_identity(current)]
    assert lookup[edition_identity(prior_year)] is programme
    assert build_programme_catalog([current], catalog) == catalog


def test_explicit_identity_survives_later_fallback_scan_and_rebuild():
    explicit = alps(explicit=True)
    previous = build_programme_catalog([explicit])
    fallback = alps(url="https://new.example.org/programme/alps")
    catalog = build_programme_catalog([fallback], previous)
    assert len(catalog["programmes"]) == 1
    programme = catalog["programmes"][0]
    assert programme["id"] == explicit.programme_key
    assert programme["editions"][0]["id"] == explicit.identity_key
    assert programme_lookup(catalog)[edition_identity(fallback)] is programme
    assert programme_lookup(build_programme_catalog([], catalog))[edition_identity(fallback)]["id"] == explicit.programme_key


@pytest.mark.parametrize("difference", ["organizer", "dates", "location", "sessions", "unknown_organizer"])
def test_near_matches_do_not_merge(difference):
    old, current = alps(), alps(explicit=True)
    if difference == "organizer":
        current.organizer = "Another university"
    elif difference == "dates":
        current.start_date = date(2027, 3, 29)
    elif difference == "location":
        current.location = "Grenoble, France"
    elif difference == "sessions":
        current.sessions = [ProgrammeSession("Session A", date(2027, 3, 28), date(2027, 4, 2))]
    else:
        old.organizer = current.organizer = "uncertain"
    catalog = build_programme_catalog([current], build_programme_catalog([old]))
    assert len(catalog["programmes"]) == 2


def test_matching_title_and_organizer_without_shared_edition_does_not_merge_history():
    old, current = alps(year=2026), alps(explicit=True)
    catalog = build_programme_catalog([current], build_programme_catalog([old]))
    assert len(catalog["programmes"]) == 2


def test_two_distinct_explicit_programmes_are_not_fuzzily_merged():
    first, second = alps(explicit=True), alps(explicit=True)
    second.programme_key = "another-distinct-school"
    second.identity_key = "another-distinct-school:2027"
    catalog = build_programme_catalog([second], build_programme_catalog([first]))
    assert len(catalog["programmes"]) == 2


def test_url_change_within_fallback_programme_keeps_one_edition():
    old, current = alps(), alps(url="https://new.example.org/alps")
    catalog = build_programme_catalog([current], build_programme_catalog([old]))
    assert len(catalog["programmes"]) == 1
    assert catalog["programmes"][0]["id"] == programme_identity(current)
    assert catalog["programmes"][0]["edition_count"] == 1
    assert programme_lookup(catalog)[edition_identity(old)] is programme_lookup(catalog)[edition_identity(current)]


def test_explicit_migration_handles_legacy_region_only_location():
    old, current = alps(), alps(explicit=True)
    old.location = "Centre Paul Langevin"
    current.location = "Europe"
    catalog = build_programme_catalog([current], build_programme_catalog([old]))
    assert len(catalog["programmes"]) == 1
    assert programme_lookup(catalog)[edition_identity(old)]["id"] == current.programme_key
    assert catalog["programmes"][0]["edition_count"] == 1


def test_historical_duplicates_merge_even_when_latest_scan_has_no_edition():
    old, explicit = alps(), alps(explicit=True)
    old.location, explicit.location = "Centre Paul Langevin", "Europe"
    previous = {"programmes": [*build_programme_catalog([old])["programmes"],
                               *build_programme_catalog([explicit])["programmes"]]}
    untouched = deepcopy(previous)
    catalog = build_programme_catalog([], previous)
    assert previous == untouched
    assert len(catalog["programmes"]) == 1
    assert catalog["programmes"][0]["edition_count"] == 1
    assert programme_lookup(catalog)[edition_identity(old)]["id"] == explicit.programme_key
    assert build_programme_catalog([], catalog) == catalog


def test_english_label_keeps_qualifier_without_changing_fallback_identity_or_links():
    candidate = alps(url="https://school.edu/math")
    candidate.title = "2027 Probability School (Montréal, Canada)"
    candidate.organizer = "SLMath"
    programme, = build_programme_catalog([candidate])["programmes"]
    edition, = programme["editions"]
    # Values published by the original title normalizer.
    assert programme["id"] == "programme:1a733bbd984b8008"
    assert programme["slug"] == "probability-school-montréal-canada-6310e57e"
    assert edition["id"] == "edition:1fff6d49f1bfca59"
    assert edition["detail_path"] == "opportunities/2027-probability-school-montr%C3%A9al-canada-af2c69e3.html"
    assert programme["title"] == "Probability School (Montréal, Canada)"
    assert edition["title"] == candidate.title


@pytest.mark.parametrize("original, legacy, corrected", [
    ("Ricci Flow (SLMath)", "Ricci Flow (SLMath", "Ricci Flow (SLMath)"),
    ("Geometry 2027: Growth (CRM)", "Geometry : Growth (CRM", "Geometry: Growth (CRM)"),
    ("Research (2027, Canada)", "Research (, Canada", "Research (Canada)"),
    ("Winter School (Paris, 2027)", "Winter School (Paris", "Winter School (Paris)"),
    ("(ABC) School (2027)", "ABC) School", "(ABC) School"),
])
def test_retained_english_labels_only_repair_generated_names(original, legacy, corrected):
    candidate = alps(explicit=True)
    candidate.title = original
    previous = build_programme_catalog([candidate])
    old, = previous["programmes"]
    old.update(slug="kept-from-gh-pages", title=legacy)
    untouched = deepcopy(previous)
    for current in ([], [candidate]):
        repaired = build_programme_catalog(current, previous)
        record, = repaired["programmes"]
        assert record["title"] == corrected
        assert record["slug"] == old["slug"] and record["id"] == old["id"]
        assert record["editions"] == old["editions"]
        assert build_programme_catalog(current, repaired) == repaired
    assert previous == untouched
    old["title"] = "Preserve this editorial name"
    assert build_programme_catalog([candidate], previous)["programmes"][0]["title"] == old["title"]
