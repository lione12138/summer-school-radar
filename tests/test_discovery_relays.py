"""Third-party summaries can lead to an official search but cannot supply evidence."""
from datetime import date

import pytest

from research_school_radar.discovery_filter import (
    aggregator_discovery_leads, filter_discovery_results, resolution_plan,
)
from research_school_radar.search import SearchResult


DAY = date(2026, 12, 30)


@pytest.mark.parametrize("host,title", [
    ("caisdeoportunidades.com.br", "International Cavafy Summer School 2027"),
    ("campusreality.in", "PSI Summer Student Programme 2027"),
    ("fellowshipsguide.com", "Aalto University International Summer Research Programme 2027"),
    ("grantforyouth.com", "EPFL Summer Research Program 2027"),
    ("linkforscholarship.com", "EPFL Summer Research Program 2027"),
    ("opportunitiesradar.com", "HKU Summer Research Programme 2027"),
    ("scholarshiptally.com", "EPFL Summer Research Program 2027"),
    ("vishvo.com", "Santa Fe Institute Summer Research Program 2027"),
])
def test_relay_can_only_propose_the_named_programme(host, title):
    hit = SearchResult(f"{title}: Apply now", f"https://www.{host}/call", "Unverified cost", "query")
    result = filter_discovery_results([hit], today=DAY)
    assert not result.accepted
    assert result.rejected == {"aggregator_domain": 1}
    leads = aggregator_discovery_leads([hit], today=DAY)
    assert leads == [hit]
    assert resolution_plan([hit], leads, DAY) == ([f"{title} application -site:www.{host}"], [])


def test_shared_leads_preserve_the_official_page_and_unrelated_hosts():
    title = "EPFL Summer Research Program 2027"
    relays = [
        SearchResult(f"{title}: {label}", f"https://{host}/call", "", "query")
        for host, label in [("grantforyouth.com", "Application"), ("scholarshiptally.com", "Who qualifies")]
    ]
    others = [
        SearchResult(title, "https://www.epfl.ch/education/summer-research/", "", "query"),
        SearchResult("CERN Summer Student Programme 2027", "https://jobs.smartrecruiters.com/CERN/1", "", "query"),
        SearchResult("Cycladic Field School 2027", "https://www.archaeological.org/fieldwork/keros/", "", "query"),
        SearchResult("Summer School 2027", "https://notvishvo.com/call", "", "query"),
    ]
    hits = relays + others
    assert filter_discovery_results(hits, today=DAY).accepted == others
    leads = aggregator_discovery_leads(hits, today=DAY)
    assert leads == relays
    assert resolution_plan(hits, leads, DAY) == ([f"{title} application -site:grantforyouth.com"], [])
