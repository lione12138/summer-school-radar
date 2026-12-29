"""Regression cases for country filters built from attendance evidence."""
from dataclasses import replace

import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.venue_facets import venue_facets


@pytest.fixture
def school():
    return replace(
        sample_candidate({}), mode="in-person", mode_evidence="", organizer="University of Tokyo",
        summary="The grant is funded by Germany.", eligibility="Applicants must study in Canada.",
    )


@pytest.mark.parametrize(("place", "countries", "cities"), [
    ("Cambridge, Massachusetts", ("United States",), ("Cambridge",)),
    ("College Station, Texas", ("United States",), ("College Station",)),
    ("New York, NY", ("United States",), ("New York",)),
    ("North campus in Burlington, Vermont USA", ("United States",), ("Burlington",)),
    ("Boulder, CO 80305", ("United States",), ("Boulder",)),
    ("University of Illinois Urbana-Champaign, Urbana, IL", ("United States",), ("Urbana",)),
    ("Portland, ME / London, England", ("United States", "United Kingdom"), ("Portland", "London")),
    ("Bern, Switzerland / Fort Collins, Colorado", ("Switzerland", "United States"), ("Bern", "Fort Collins")),
    ("Athens, OH", ("United States",), ("Athens",)),
    ("Athens, Attica, Central Greece, and the Peloponnese", ("Greece",), ("Athens",)),
    ("National Technical University of Athens, Greece – Zografou Campus", ("Greece",), ()),
    ("Hannathon, northern Israel", ("Israel",), ("Hannathon",)),
    ("Belfast, Northern Ireland", ("United Kingdom",), ("Belfast",)),
])
def test_locality_and_complete_country_labels(school, place, countries, cities):
    result = venue_facets(replace(school, location=place))
    assert result.countries == countries
    assert result.cities == cities


@pytest.mark.parametrize("place", [
    "Cambridge", "Pisa", "Bloomington", "Massachusetts", "Tbilisi, Georgia", "Tel Aviv, IL",
    "New Delhi, IN", "Berlin, DE", "Portland", "Funding from Cambridge, Massachusetts",
    "Online, California", "Applications from Greece – Zografou Campus",
])
def test_unknown_and_ambiguous_names_remain_unclassified(school, place):
    assert not venue_facets(replace(school, location=place)).countries


@pytest.mark.parametrize(("evidence", "country"), [
    ("Onsite in Pisa (Italy) APPLICATION DEADLINE Register before January.", "Italy"),
    ("DESY sites in Hamburg and Zeuthen.", "Germany"),
    ("Participants must work on-site in Cambridge (United Kingdom).", "United Kingdom"),
    ("Onsite in Pisa (Italy) or Bern (Switzerland).", None),
    ("No on-site in Pisa (Italy).", None),
    ("Previously on-site in Pisa (Italy).", None),
    ("Onsite in Cambridge (Massachusetts).", None),
    ("Onsite in Boston (USA).", None),
    ("Visits to DESY sites in Hamburg and Zeuthen are optional.", None),
    ("Travel support for students in Pisa (Italy).", None),
])
def test_single_attendance_statement_agrees_with_region(school, evidence, country):
    result = venue_facets(replace(school, location="Europe", mode_evidence=evidence))
    assert result.countries == ((country,) if country else ())
    assert result.basis == ("attendance_text" if country else "unknown")
