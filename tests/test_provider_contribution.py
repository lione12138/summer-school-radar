from dataclasses import replace
from datetime import date

from research_school_radar.candidate_io import candidate_to_dict
from research_school_radar.discovery_benchmark import evaluate, evaluate_rotation
from research_school_radar.extract import sample_candidate
from research_school_radar.query_metrics import contribution_summary, provider_contribution, search_edition_metrics
from research_school_radar.record_audit import reviewed_facts
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 25)


def _entry(**kwargs):
    return replace(sample_candidate({}), source_layer="discovery", discovery_verified=True, **kwargs)


def _capture(eligible, previous, hits, outcomes, day=DAY, number=1):
    capture = {
        "generated": day.isoformat(), "query_round": number, "results": hits, "outcomes": outcomes,
        "query_providers": {"q1": "serper", "q2": "brave"},
    }
    capture["provider_contribution"] = provider_contribution(capture, eligible, previous)
    return capture


def _snapshot(*rows):
    return {"generated": "2026-12-24", "opportunities": [candidate_to_dict(r) for r in rows]}


def _published(url, **extra):
    return dict(url=url, outcome="published", fetched=True, **extra)


def test_shared_accepted_path_inherits_both_providers_and_ignores_rechecks_and_rejected_results():
    with evaluation_date(DAY):
        old = _entry(identity_key="previous", source_url="https://uni.edu/old/")
        recheck = _entry(identity_key="unsearched", source_url="https://uni.edu/recheck/")
        tracks = [replace(old, identity_key=k, source_url="https://uni.edu/call/") for k in ("a", "b")]
        hits = [
            dict(url="https://uni.edu/list", provider="brave", retained=True),
            dict(url="https://uni.edu/list/?utm_source=news", provider="serper", retained=False),
            dict(url=old.source_url, provider="serper"),
            dict(url=old.source_url, provider="brave", rejection="wrong_year"),
        ]
        outcomes = [
            _published(tracks[0].source_url, linked_from="https://uni.edu/landing"),
            dict(url=hits[0]["url"], fetched=True, resolved_url="https://uni.edu/landing", outcome="no_extraction"),
            _published(old.source_url),
        ]
        capture = _capture([old, recheck, *tracks], _snapshot(old), hits, outcomes)
        capture["rechecks"] = [_published(recheck.source_url)]
    stats = contribution_summary([capture])
    assert stats["eligible"] == 3 and stats["known"] == 1
    assert stats["new"] == stats["shared_new"] == 2
    assert stats["providers"]["serper"] == dict(eligible=3, new=2, exclusive_new=0)
    assert stats["providers"]["brave"] == dict(eligible=2, new=2, exclusive_new=0)


def test_rotation_deduplicates_recurring_eligible_edition_and_compares_observed_provider_overlap():
    with evaluation_date(DAY):
        candidate = _entry()
        url = candidate.source_url
        first = _capture([candidate], _snapshot(), [dict(url=url, provider="serper")], [_published(url)])
        other = replace(candidate, source_url="https://uni.edu/moved", deadline=date(2027, 2, 2))
        second = _capture([other], dict(_snapshot(candidate), generated=DAY.isoformat()),
                          [dict(url=other.source_url, provider="brave")],
                          [_published(other.source_url)], day=date(2026, 12, 26), number=2)
        assert contribution_summary([first])["providers"]["serper"]["exclusive_new"] == 1
        assert contribution_summary([second])["new"] == 0
    gold = {"as_of": DAY.isoformat(), "programmes": [
        dict(url="https://uni.edu/unrelated", id="one", start="2027-05-10", end="2027-05-18", deadline="2027-01-15"),
    ]}
    assert evaluate(gold, first)["provider_contribution"]["new"] == 1
    aggregate = evaluate_rotation(gold, [second, first])["provider_contribution"]
    assert aggregate["eligible"] == aggregate["new"] == aggregate["shared_new"] == 1
    assert all(d["exclusive_new"] == 0 for d in aggregate["providers"].values())
    second["provider_contribution"]["prior_date"] = "2026-12-23"
    assert evaluate_rotation(gold, [first, second])["provider_contribution"]["new"] is None
    del first["provider_contribution"]
    assert evaluate_rotation(gold, [second, first])["provider_contribution"] is None


def test_missing_inputs_are_not_new_hits_or_zero_eligible_scans():
    with evaluation_date(DAY):
        row = _entry()
        hits = [dict(url=row.source_url, provider="serper")]
        capture = _capture([row], {}, hits, [_published(row.source_url)])
        report = contribution_summary([capture])
        assert report["eligible"] == 1 and report["new"] is report["known"] is None
        assert report["providers"]["serper"]["exclusive_new"] is None
        assert provider_contribution({"results": hits}, [row], _snapshot()) is None
        missing = {"results": hits, "accepted_urls": [row.source_url], "outcomes": []}
        assert provider_contribution(missing, [row], _snapshot()) is None
        assert provider_contribution({"results": [], "outcomes": []}, [], _snapshot()) is None
        incomplete = _capture([row], _snapshot(), hits, [dict(url=row.source_url, fetched=True)])
        assert contribution_summary([incomplete]) is None
        complete = _capture([], _snapshot(row), hits, [dict(url=row.source_url, outcome="audit_rejected")])
        assert contribution_summary([complete])["new"] == 0


def test_hidden_previous_record_is_not_previously_eligible_and_invalid_ledger_is_unknown():
    with evaluation_date(DAY):
        row = _entry()
        hits = [dict(url=row.source_url, provider="serper")]
        prior = dict(_snapshot(row), publication_audit={"policy": "a" * 64, "approved": []})
        capture = _capture([row], prior, hits, [_published(row.source_url)])
        assert contribution_summary([capture])["new"] == 1
        prior["publication_audit"] = None
        capture = _capture([row], prior, hits, [_published(row.source_url)])
        assert contribution_summary([capture])["new"] is None


def _same_day(*rows):
    snapshot = dict(_snapshot(*rows), generated=DAY.isoformat(),
                    publication_audit={"policy": "a" * 64, "approved": [reviewed_facts(r) for r in rows]})
    manifest = {"generated": DAY.isoformat(), "mode": "full", "healthy": True,
                "ai": {"broad_discovery": {"query_round": 11}}}
    return snapshot, manifest


def test_same_day_recheck_utm_and_changed_deadline_do_not_inflate_new_edition_counts():
    with evaluation_date(DAY):
        url = "https://uni.edu/school"
        old = _entry(source_url=url + "/?utm_source=feed", organizer="", programme_key="")
        current = replace(old, source_url=url, deadline=date(2027, 2, 2))
        previous, manifest = _same_day(old)
        hits = [dict(url=url, provider="brave"), dict(url=url + "/?utm_campaign=q", provider="serper")]
        capture = _capture([current], previous, hits, [_published(url)], number=12)
        assert search_edition_metrics(capture) == {"search_eligible_editions": 1}
        capture["provider_contribution"] = provider_contribution(
            capture, [current], previous, previous_manifest=manifest,
        )
    assert search_edition_metrics(capture) == {
        "search_eligible_editions": 1, "search_known_editions": 1, "search_new_editions": 0,
    }
    assert contribution_summary([capture])["shared_new"] == 0


def test_same_day_counts_only_approved_tracks_on_a_shared_page():
    with evaluation_date(DAY):
        previous_track = _entry(identity_key="route-one")
        added = replace(previous_track, identity_key="route-two")
        previous, manifest = _same_day(previous_track)
        previous["opportunities"].append(candidate_to_dict(added))  # hidden, absent from the approval ledger
        hits = [dict(url=added.source_url, provider="serper")]
        capture = _capture([previous_track, added], previous, hits, [_published(added.source_url)], number=12)
        capture["provider_contribution"] = provider_contribution(
            capture, [previous_track, added], previous, previous_manifest=manifest,
        )
    assert search_edition_metrics(capture) == {
        "search_eligible_editions": 2, "search_known_editions": 1, "search_new_editions": 1,
    }


def test_untrusted_same_day_baseline_withholds_novelty_but_keeps_observed_counts():
    assert search_edition_metrics({}) == {}
    with evaluation_date(DAY):
        row = _entry()
        prior, manifest = _same_day(row)
        hits = [dict(url=row.source_url, provider="brave")]
        capture = _capture([row], prior, hits, [_published(row.source_url)], number=12)
        invalid = [
            (prior, None), (prior, dict(manifest, healthy=False)), (prior, dict(manifest, mode="refresh")),
            (prior, dict(manifest, generated="2026-12-24")), (prior, dict(manifest, ai=None)),
            (prior, dict(manifest, ai=dict(manifest["ai"], broad_discovery_enabled=False))),
            (dict(prior, generated="2026-12-26"), manifest),
            (dict(prior, publication_audit=None), manifest),
            (dict(prior, publication_audit={"policy": "a" * 64, "approved": ["broken"]}), manifest),
            (dict(prior, publication_audit={"policy": "a" * 64, "legacy_public": [], "legacy_announcements": []}), manifest),
            (dict(_snapshot(row), generated=DAY.isoformat()), manifest),
        ]
        for number in (10, 12, 13, None, "11", True, 11.0):
            invalid.append((prior, dict(manifest, ai={"broad_discovery": {"query_round": number}})))
        for snapshot, source in invalid:
            capture["provider_contribution"] = provider_contribution(
                capture, [row], snapshot, previous_manifest=source,
            )
            assert search_edition_metrics(capture) == {"search_eligible_editions": 1}
