"""Offline tests for the public directory projection, not scanner enrichment."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.audience_facets import audience_levels
from research_school_radar.browse_topics import browse_candidate, candidate_topics
from research_school_radar.models import Candidate
from research_school_radar.programme_catalog import build_programme_catalog, edition_identity
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_filters import filter_values, render_filters
from research_school_radar.site_public_api import public_api_payload
from research_school_radar.site_topics import TOPIC_FACETS, available_topic_pages, render_topic_links
from research_school_radar.venue_facets import venue_facets


@pytest.fixture
def school():
    return Candidate(
        title="International Research Summer School", type="summer school", organizer="Test Institute",
        source_layer="1", region_priority="Europe", location="Europe", mode="in-person",
        start_date=date(2027, 6, 21), end_date=date(2027, 6, 25), duration_days=5,
        deadline=date(2027, 3, 1), deadline_status="open", funding_available=True,
        funding_type=["travel grant"], funding_evidence="Travel grants are available.",
        topic_keywords=[], eligibility="", target_level="uncertain", fee="EUR 100", fee_eur=100,
        source_url="https://example.edu/school", application_link="https://example.edu/apply",
        summary="", recommendation_reason="", risk_points="",
    )


@pytest.mark.parametrize(("location", "countries", "cities"), [
    ("Boston and Cambridge, Massachusetts, USA", ("United States",), ("Boston", "Cambridge")),
    ("Waterloo, Ontario, Canada", ("Canada",), ("Waterloo",)),
    ("Berlin, Germany and Lyon, France", ("Germany", "France"), ("Berlin", "Lyon")),
    ("Berlin, Germany / Leuven, Belgium", ("Germany", "Belgium"), ("Berlin", "Leuven")),
    ("U.K. / England / the Netherlands", ("United Kingdom", "Netherlands"), ()),
    ("DESY sites in Hamburg and Zeuthen", ("Germany",), ("Hamburg", "Zeuthen")),
    ("Hildesheim, Lower Saxony, DE", ("Germany",), ("Hildesheim",)),
    ("University of Tokyo", ("Japan",), ()),
    ("Brunico (Italy)", ("Italy",), ("Brunico",)),
    ("OIST, Okinawa, Japan", ("Japan",), ()),
    ("North America", (), ()),
    ("Cambridge", (), ()),
])
def test_explicit_locations_only(school, location, countries, cities):
    candidate = replace(school, location=location, organizer="UC Berkeley",
                        eligibility="Open to students in Spain.", summary="Funding from Germany.")
    venue = venue_facets(candidate)
    assert venue.countries == countries
    assert venue.cities == cities
    assert filter_values(candidate)["country"] == "|".join(countries)


def test_attendance_evidence_must_agree_with_region(school):
    # A region does not identify the venue. Only an attendance statement can fill the gap.
    student = replace(school, location="North America", mode_evidence="Participants must work on-site in Princeton, New Jersey.")
    venue = venue_facets(student)
    assert venue.countries == ("United States",)
    assert venue.basis == "attendance_text"
    assert not venue_facets(replace(student, location="Europe")).countries
    assert not venue_facets(replace(student, mode_evidence="Previously on-site in Princeton, New Jersey.")).countries
    assert not venue_facets(replace(student, mode_evidence="Funding from Princeton, New Jersey.")).countries


@pytest.mark.parametrize(("label", "text", "expected"), [
    ("Graduate students", "Graduate students must be nominated.", ["graduate"]),
    ("uncertain", "Upper-level undergraduate and graduate students.", ["undergraduate", "graduate"]),
    ("uncertain", "Applications are invited from M.A. and PhD students.", ["master", "phd"]),
    ("PhD", "Applicants must not yet have started a PhD programme.", []),
    ("PhD", "Master's students interested in pursuing a Ph.D.", ["master"]),
    ("PhD", "PhD students are not eligible. Postdocs may apply.", ["postdoc"]),
    ("phd", "Open to undergraduate students mentored by PhD students.", ["undergraduate"]),
    ("post-doctoral", "Post-doctoral fellows and early-career researchers.", ["postdoc", "early-career"]),
    ("undergraduate, master", "Applicants who already hold a master’s degree are ineligible.",
     ["undergraduate", "master"]),
    ("MSc", "Master degree in Engineering required.", []),
    ("uncertain", "No explicit eligibility restrictions were listed.", []),
])
def test_current_audience_is_not_prior_or_prospective_degree(school, label, text, expected):
    candidate = replace(school, target_level=label, eligibility=text)
    assert audience_levels(candidate) == expected
    assert filter_values(candidate)["level"] == "|".join(expected)


def test_scoped_audience_and_unknown_filter(school):
    candidate = replace(school, title="Undergraduate Summer School", location="Kyoto, Japan",
                        topic_keywords=["AI", "artificial intelligence"])
    invitation = replace(school, summary="An opportunity for undergraduate and graduate students.")
    assert audience_levels(invitation) == ["undergraduate", "graduate"]
    assert not audience_levels(replace(school, summary="Postdoctoral fellows teach the programme."))
    soup = BeautifulSoup(render_filters([candidate, school]), "html.parser")
    for field in ("country", "level", "topic"):
        unknown = soup.select(f"#filter-{field} [value=unknown]")
        assert len(unknown) == 1 and unknown[0]["data-label-zh"] == "暂未核实"
    assert len(soup.select('#filter-topic [value="artificial intelligence"]')) == 1
    assert "unknown" not in render_filters([candidate])
    assert filter_values(replace(candidate, funding_available=False, funding_type=["housing"]))["benefit"] == ""


def test_subject_labels_do_not_mutate_audited_metadata(school):
    geometry = replace(school, title="Min-Max Methods in Geometry", topic_keywords=["law"],
                       primary_topics=["law"], topic_evidence={"law": "Weyl law and equidistribution."})
    translated = replace(school, title="Modélisation mathématiques et intelligence artificielle")
    assert candidate_topics(geometry) == ["mathematics"]
    assert candidate_topics(translated) == ["mathematics", "artificial intelligence"]
    assert browse_candidate(browse_candidate(translated)) == browse_candidate(translated)
    assert geometry.topic_keywords == ["law"] and not translated.topic_keywords
    assert edition_identity(geometry) == edition_identity(browse_candidate(geometry))
    broad = replace(school, topic_keywords=["AI", "climate", "mathematics", "engineering", "physics", "history"],
                    summary="An experience in mathematical research.")
    assert browse_candidate(broad).primary_topics == ["mathematics"]
    assert "artificial intelligence" in browse_candidate(broad).secondary_topics
    assert candidate_topics(replace(school, title="Summer Research Project", topic_keywords=["literature"],
                                    topic_evidence={"literature": "Complete a literature review."})) == []


def test_topic_landings_require_two_programmes_and_only_primary_subjects():
    programmes = [
        {"primary_topics": ["mathematical physics", "materials science"]},
        {"primary_topics": ["algebra", "astronomy", "engineering"], "secondary_topics": ["chemistry"]},
        {"primary_topics": ["chemistry"]},
    ]
    assert {f.key for f, _ in available_topic_pages(programmes)} == {"mathematics", "physics", "engineering"}


def test_every_published_subject_has_a_drawn_icon():
    soup = BeautifulSoup(render_topic_links([(facet, []) for facet in TOPIC_FACETS]), "html.parser")
    for facet in TOPIC_FACETS:
        icon = soup.select_one(f'a[href="topics/{facet.key}.html"] svg')
        assert icon and icon.select_one("path, ellipse, rect, circle"), facet.key


def test_future_and_open_api_share_safe_links_ids_and_facets(school):
    candidate = replace(
        school, location="Toulouse, France / Berlin, Germany", target_level="PhD",
        application_opens=date(2027, 1, 5), opening_evidence="Applications open January 5, 2027.",
        topic_keywords=["AI", "artificial intelligence"], identity_key="provider:school:2027",
    )
    with evaluation_date(date(2027, 1, 1)):
        future = replace(candidate, deadline_status="not_open", failed_hard_conditions=["applications are not open yet"])
        upcoming = public_api_payload([], upcoming_candidates=[future])["upcoming_calls"][0]
        assert not public_api_payload([], upcoming_candidates=[replace(future, opening_evidence="")])["upcoming_calls"]
    with evaluation_date(date(2027, 1, 5)):
        record = public_api_payload([candidate])["opportunities"][0]
        edition = build_programme_catalog([candidate])["programmes"][0]["editions"][0]
        unsafe = public_api_payload([replace(candidate, application_link="javascript:alert(1)")])["opportunities"][0]
    assert record["id"] == record["edition_id"] == "provider:school:2027"
    for key in ("id", "edition_id", "programme_id", "countries", "levels", "benefits", "filter_topics"):
        assert record[key] == upcoming[key]
    assert record["countries"] == ["France", "Germany"]
    assert record["levels"] == ["phd"]
    assert record["benefits"] == ["travel"]
    assert record["filter_topics"] == record["primary_topics"] == ["artificial intelligence"]
    assert record["financial_summary_zh"]
    for item in (record, upcoming, edition):
        assert item["source_url"] == school.source_url
        assert item["application_url"] == school.application_link
    assert unsafe["application_url"] == "" and unsafe["official_url"] == school.source_url
    assert "mode_evidence" not in record and "failed_hard_conditions" not in upcoming
