"""Bounded search should prefer a programme page over a notice forwarding it."""
from datetime import date

import pytest

from research_school_radar.discovery_filter import filter_discovery_results, secondary_listing
from research_school_radar.empty_source_recovery import budgeted_pages
from research_school_radar.search import SearchResult


DAY = date(2026, 12, 30)


def hit(host_path, title):
    return SearchResult(title, "https://" + host_path, "Official application deadline in 2027", "schools")


PARTNER_TITLE = "[Japan] Kyoto University – Summer Research Program"
PARTNER_PATH = "oia.college.edu/2026/11/06/japan-kyoto-university-summer-research-program/"
EXCHANGE_TITLE = "[Exchange Opportunity] International Summer School 2027 at ..."
EXCHANGE_PATH = "global.college.edu/2026/12/10/exchange-opportunity-school-at-university-of-liverpool/"


@pytest.mark.parametrize("notice", [
    hit(PARTNER_PATH, PARTNER_TITLE),
    hit(EXCHANGE_PATH, EXCHANGE_TITLE),
    hit("https-lab-edu-443.webvpn.college.edu/school", "International Summer School 2027"),
    hit("lists.org/mailman3/hyperkitty/list/a%40lists.org/thread/ABC123/", "Physics Winter School 2027"),
    hit("forum.org/discussion/call-for-applications-phd-summer-school-2027", "PhD Summer School 2027"),
])
def test_relay_is_still_available_for_spare_slots_or_protected_rechecks(notice):
    school = hit("economics.org/summer-school/", "Summer School - CEMFI, Madrid")
    weak = hit("other.edu/admissions", "Graduate admissions")
    assert secondary_listing(notice)
    assert filter_discovery_results([notice, school], today=DAY).accepted == [notice, school]
    assert budgeted_pages([notice, school], today=DAY, limit=1) == [school]
    assert budgeted_pages([notice, weak], today=DAY, limit=1) == [notice]
    assert budgeted_pages([notice, school], today=DAY, limit=2) == [school, notice]
    assert budgeted_pages([notice, school], today=DAY, limit=1, protected={notice.url}) == [notice]


@pytest.mark.parametrize("direct", [
    hit(PARTNER_PATH.replace("oia.college.edu", "global.kyoto-u.ac.jp"), PARTNER_TITLE),
    hit(PARTNER_PATH.replace("japan-", "summer-"), PARTNER_TITLE),
    hit(PARTNER_PATH.replace("oia.", "school."), PARTNER_TITLE),
    hit(PARTNER_PATH, "Kyoto University – Summer Research Program"),
    hit(EXCHANGE_PATH.replace("/2026/12/10/", "/"), EXCHANGE_TITLE),
    hit(EXCHANGE_PATH, "International Summer School 2027 – Apply now"),
    hit("webvpn.college.edu/summer-school", "International Summer School 2027"),
    hit("lists.org/hyperkitty/list/a@lists.org/summer-school", "Winter School 2027"),
    hit("forum.org/discussion/doctoral-summer-school-2027", "Doctoral Summer School 2027"),
    hit("forum.org/discussion/call-for-applications-2027", "Doctoral Summer School 2027"),
])
def test_similar_host_title_or_path_alone_does_not_demote_a_school(direct):
    assert not secondary_listing(direct)
