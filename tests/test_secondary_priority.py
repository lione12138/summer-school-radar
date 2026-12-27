from datetime import date

import pytest

from research_school_radar.discovery_filter import aggregator_discovery_leads, filter_discovery_results, secondary_listing
from research_school_radar.empty_source_recovery import budgeted_pages
from research_school_radar.search import SearchResult


DAY = date(2026, 12, 27)


def hit(path, title="Apply to Lake Summer School 2027"):
    return SearchResult(title, "https://" + path, "", "summer schools")


@pytest.mark.parametrize("path,credit", [
    ("www.inomics.com/course/lake-summer-school-2027-1555984", " | INOMICS"),
    ("world-wide.org/workshops/lake-summer-school-frrdc2vu", " - World Wide"),
    ("networks.h-net.org/group/announcements/20170594/lake-summer-school", ""),
    ("www2.fundsforngos.org/individuals/open-call-lake-summer-school-2027/", " - fundsforNGOs"),
    ("morrowguide.com/opportunities/lake-summer-school-2027-lfepdx", ""),
    ("opportunitiesforeveryone.net/applications-are-now-open-for-the-lake-summer-school-2027/",
     " | opportunitiesforeveryone.net"),
])
def test_listing_sections_yield_to_first_party_programmes_but_remain_eligible(path, credit):
    repost = hit(path, "Apply to Lake Summer School 2027" + credit)
    official = hit("lake.edu/school", "Lake Summer School")
    assert secondary_listing(repost)
    assert filter_discovery_results([repost], today=DAY).accepted == [repost]
    assert aggregator_discovery_leads([repost], today=DAY) == []
    assert budgeted_pages([repost, official], today=DAY, limit=1) == [official]
    assert budgeted_pages([repost, official], today=DAY, limit=2) == [official, repost]


@pytest.mark.parametrize("path,title", [
    ("lake.edu/course/summer-school-2027-1555984", "Lake Summer School 2027 | INOMICS"),
    ("conference.org/workshops/lake-summer-school-frrdc2vu", "Lake Summer School 2027"),
    ("world-wide.org.example.edu/workshops/lake-summer-school-frrdc2vu", "Lake Summer School 2027"),
    ("world-wide.org/events/lake-summer-school-2027", "Lake Summer School 2027"),
    ("inomics.com/course/lake-summer-school-2027-1555984", "Summer School 2027 hosted by INOMICS"),
    ("networks.h-net.org/group/announcements/123/lake-summer-school", "H-Net Summer School 2027"),
    ("morrowguide.com/opportunities/morrow-guide-summer-school-2027", "Summer School 2027"),
    ("opportunitiesforeveryone.net/our-summer-school-2027", "Summer School 2027"),
    ("www2.fundsforngos.org/individuals/open-call-grants", "Apply to Lake Summer School 2027"),
])
def test_matching_path_alone_or_a_publishers_own_course_is_not_deferred(path, title):
    assert not secondary_listing(hit(path, title))
