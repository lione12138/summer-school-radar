from dataclasses import replace
from datetime import date

from research_school_radar.candidate_io import candidate_to_dict
from research_school_radar.discovery_benchmark import evaluate, evaluate_rotation
from research_school_radar.extract import sample_candidate
from research_school_radar.query_metrics import provider_contribution, contribution_summary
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
