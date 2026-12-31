"""Regression cases for country filters built from attendance evidence."""
from dataclasses import replace

import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.venue_facets import COUNTRIES, venue_facets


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
    ("Dalhousie University in Halifax, Nova Scotia, Canada", ("Canada",), ("Halifax",)),
    ("Research Centre in Frankfurt am Main, Germany", ("Germany",), ("Frankfurt am Main",)),
    ("Ubatuba, North Coast of São Paulo, Brazil", ("Brazil",), ("Ubatuba",)),
    ("RIKEN Wako Campus, Saitama, Japan", ("Japan",), ("Wako",)),
    ("Torre del Greco, Naples, Italy", ("Italy",), ("Torre del Greco",)),
    ("NBI, Blegdamsvej 17 DK-2100 Copenhagen", ("Denmark",), ("Copenhagen",)),
    ("ENS Paris-Saclay 4 avenue des Sciences 91190 Gif-sur-Yvette France", ("France",), ("Gif-sur-Yvette",)),
    ("ICTP, Strada Costiera, 11 I - 34151 Trieste (Italy)", ("Italy",), ("Trieste",)),
    ("Vienna/Austria", ("Austria",), ("Vienna",)),
    ("UK/USA", ("United Kingdom", "United States"), ()),
    ("UIC’s West Campus / UC Berkeley campus", ("United States",), ("Chicago", "Berkeley")),
    ("University of Lucerne / EMBL Heidelberg", ("Switzerland", "Germany"), ("Lucerne", "Heidelberg")),
    ("UC San Diego campus / Ottawa, Ontario, Canada", ("United States", "Canada"), ("San Diego", "Ottawa")),
    ("Medical College of Wisconsin Milwaukee Campus", ("United States",), ("Milwaukee",)),
    ("Purdue University West Lafayette campus", ("United States",), ("West Lafayette",)),
    ("NIOZ on Texel", ("Netherlands",), ()),
    ("Coimbra (POR)", ("Portugal",), ("Coimbra",)),
])
def test_locality_and_complete_country_labels(school, place, countries, cities):
    result = venue_facets(replace(school, location=place))
    assert result.countries == countries
    assert result.cities == cities
    assert all(COUNTRIES[name] for name in countries)


@pytest.mark.parametrize("place", [
    "Cambridge", "Pisa", "Bloomington", "Massachusetts", "Tbilisi, Georgia", "Tel Aviv, IL",
    "New Delhi, IN", "Berlin, DE", "Portland", "Funding from Cambridge, Massachusetts",
    "Online, California", "Applications from Greece – Zografou Campus",
    "EMBL", "West Campus", "Training hosted by UC Berkeley campus", "UIC", "Grant from Rice University",
    "Coimbra", "Copenhagen", "DK-2100", "91190 Gif-sur-Yvette", "35 Km from Pisa",
    "Funding from a laboratory in DK-2100 Copenhagen", "Sponsored by EMBL Heidelberg / Rice University",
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


@pytest.mark.parametrize("quote", [
    "The Summer School will be held on campus in Pisa, at Polo Nobili, via Alessandro Volta, 4.",
    "The Summer School will be held on campus, in Pisa, at Polo Fibonacci, via Filippo Buonarroti, 3.",
    "The Summer School will be held on campus in Pisa, in Pisa, at Centro Congressi Le Benedettine, "
    "Piazza San Paolo a Ripa D’Arno, 16 .",
    "Lessons will be held in Pisa, at Palazzo della Sapienza (Aula IV and Aula VI), Via Curtatone e Montanara, 15.",
    "Onsite in Pisa (Italy).",
])
def test_city_matches_current_attendance_address(school, quote):
    result = venue_facets(replace(school, location="Pisa", mode_evidence=quote))
    assert result.countries == ("Italy",) and result.cities == ("Pisa",)
    assert result.basis == "attendance_text"


@pytest.mark.parametrize("quote", [
    "The Summer School will be held on campus in Pisa.",
    "The Summer School will be held on campus in Pisa, at Polo Nobili, Market Street, 4.",
    "The Summer School will be held on campus in Pisa, at Polo Nobili, via Alessandro Volta, 78.",
    "Last year the Summer School will be held in Pisa, at Polo Nobili, via Alessandro Volta, 4.",
    "The course will be held in Pisa, at Polo Nobili, via Alessandro Volta, 4. Lessons will be held in Rome.",
    "Applications to the University of Pisa, at Polo Nobili, via Alessandro Volta, 4.",
    "The school will be held on campus in Turin, at Polo Nobili, via Alessandro Volta, 4.",
    "Onsite in Berlin (Germany).",
    "Onsite in Pisa (Italy) or Bern (Switzerland).",
])
def test_city_needs_unambiguous_matching_teaching_evidence(school, quote):
    result = venue_facets(replace(school, location="Pisa", organizer="EMBL Heidelberg", mode_evidence=quote))
    assert not result.countries and not result.cities


def test_venue_names_are_never_read_from_an_affiliation_or_website(school):
    row = replace(school, location="Europe", organizer="EMBL Heidelberg",
                  summary="Visit the UC Berkeley campus.", source_url="https://www.unifr.ch/education/")
    assert not venue_facets(row).countries
    assert not venue_facets(replace(row, location="Cambridge", mode_evidence="On-site in Boston (USA).")).countries
    confirmed = venue_facets(replace(row, location="Cambridge", mode_evidence="On-site in Cambridge (USA)."))
    assert confirmed.countries == ("United States",) and confirmed.cities == ("Cambridge",)
