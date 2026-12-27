from datetime import date
from pathlib import Path

import pytest

from research_school_radar.candidate_io import candidate_to_dict
from research_school_radar.discovery_filter import alternate_reports, discovery_url_key
from research_school_radar.empty_source_recovery import budgeted_pages, discovery_queue, grouped_query_plan
from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.run_date import evaluation_date
from research_school_radar.search import SearchResult
from research_school_radar.utils import load_yaml


DAY = date(2026, 12, 28)
PROFILE = load_yaml(Path("config/profile.yaml"))


def hit(name, path, query="research"):
    return SearchResult(name, "https://" + path, "", query)


def calls(n):
    return [hit(f"Physics Summer School 2027 – Project {i}", f"campus{i}.edu/summer-school-2027") for i in range(n)]


def trial(*hits):
    return [{"start": str(DAY), "end": str(DAY), "urls": [h.url for h in hits]}]


def snapshot(n):
    row = apply_hard_filters(sample_candidate(PROFILE), PROFILE)
    row.source_layer = "discovery"
    row.discovery_verified = True
    return {"opportunities": [dict(candidate_to_dict(row), source_url=f"https://old.edu/{i}", identity_key=str(i))
                              for i in range(n)]}


@pytest.mark.parametrize("relay", [
    hit("Physics Summer School 2027", "campus.edu/newsletters/134/item.html"),
    hit("Physics Summer School 2027 - Board Jobs", "board.org/jobs?view=opportunities&opportunity=school"),
    hit("Fieldwork and Field School Opportunities List", "campus.edu/field"),
])
def test_relay_yields_only_to_a_strong_lead(relay):
    fresh = hit("Marine Winter School", "marine.edu/winter")
    weak = hit("Graduate Admissions", "other.edu/admissions")
    assert budgeted_pages([relay, fresh], today=DAY, limit=1) == [fresh]
    assert budgeted_pages([relay, weak], today=DAY, limit=1) == [relay]
    assert budgeted_pages([relay, fresh], today=DAY, limit=2) == [fresh, relay]


def test_same_acronym_edition_needs_one_matching_direct_call_not_just_a_keyword():
    official = hit("XYZ Summer School 2027 – Call for applications", "training.xyz.int/events/apply")
    mirror = hit("XYZ Summer School 2027: Apply today", "guide.org/xyz-summer-school-2027/")
    partner = hit("XYZ Summer School 2027: Apply today", "partner.edu/xyz-summer-school-2027/")
    other = hit("XYZ Summer School 2028", "guide.org/xyz-summer-school-2028/")
    separate = hit("XYZ Summer School 2027: Part B", "guide.org/xyz-summer-school-2027-b/")
    assert alternate_reports([official, mirror, partner, other, separate], DAY) == {mirror.url}
    assert not alternate_reports([mirror], DAY)
    second = hit(official.title, "www.xyz.org/other")
    assert not alternate_reports([mirror, official, second], DAY)


def test_saturated_rechecks_protect_live_hits_without_expanding_or_double_counting_search():
    with evaluation_date(DAY):
        previous = snapshot(6)
        organic = hit("University Summer School", "old.edu/1")
        weak = [hit("Forest Winter School 2027", f"guide{i}.edu/newsletters/42/page.html") for i in range(3)]
        trials = calls(3)
        matched = set()
        selected, extra = discovery_queue([organic, *weak, *calls(42)[3:]], set(), previous, today=DAY,
                                          windows=trial(*trials), matched_rechecks=matched)
        assert matched == {organic.url} and selected[0] == organic
        assert len(selected) + len(extra) == 40 and len(extra) == 7
        assert [h.url for h in extra[-2:]] == [h.url for h in trials[:2]]
        assert all(not h.query and h.provider == "recheck" for h in extra)
        # A full set of strong organic calls cannot be displaced.
        strong, checks = discovery_queue(calls(45)[3:], set(), previous, today=DAY, windows=trial(*trials))
        assert len(strong) == 34 and len(checks) == 6


def test_unfilled_budget_revisits_existing_calls_before_expiring_trials():
    with evaluation_date(DAY):
        previous = snapshot(7)
        trials = calls(3)
        _, extra = discovery_queue([], {discovery_url_key(trials[0].url)}, previous,
                                   today=DAY, windows=trial(*trials))
        assert len(extra) == 8
        assert extra[-2].url == "https://old.edu/6" and extra[-1].url == trials[1].url


def test_active_trial_is_not_suppressed_by_recent_history_when_it_matches_organically():
    with evaluation_date(DAY):
        candidates = calls(45)
        target = candidates[0]
        selected, _ = discovery_queue(candidates, set(), snapshot(6), today=DAY, windows=trial(target),
                                      backfill={target.url})
        assert target in selected
        selected, _ = discovery_queue(candidates, set(), snapshot(6), today=DAY, backfill={target.url})
        assert target not in selected


def test_new_wordings_reuse_two_existing_slots_and_keep_their_families():
    groups = load_yaml(Path("config/queries.yaml"))["queries"]
    first, second = [grouped_query_plan(groups, today=DAY, round_number=i, limit=20) for i in (5, 13)]
    assert len(first) == len(second) == 20
    assert 'site:ac.in "summer research fellowship" 2027 stipend application' in first
    assert second['site:ac.in "summer school 2027" students "application"'] == "south_asia_pacific"
    assert any(q.startswith('"summer undergraduate research fellowship"') and family == "research_cohorts"
               for q, family in second.items())
