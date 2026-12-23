from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import requests

from research_school_radar.http_cache import HttpCache
from research_school_radar.models import Source
from research_school_radar import perimeter_recovery
from research_school_radar.extract import extract_candidate
from research_school_radar.perimeter_recovery import recover_perimeter


URL = "https://perimeterinstitute.ca/training/undergraduate-summer-programs/undergraduate-summer-school"
POST = "https://academicjobsonline.org/ajo/jobs/33186"
SOURCE = Source("Perimeter Undergraduate Summer School", URL, "1", "North America", "summer_school")
ERROR = f"{SOURCE.name}: 403 Client Error: Forbidden for url: {URL}"


@pytest.fixture
def case(tmp_path, monkeypatch):
    cache = HttpCache(tmp_path)
    year = date.today().year + 1
    official = f"""<h1>Undergraduate Summer School</h1>
        <div class="block-field-block--node--landing-page--body"><div class="field--body">
        Perimeter Institute will host a two-week undergraduate school from June 14-25, {year}.
        </div></div><p class="cta">Applications are now OPEN Deadline: Jan 17, {year}
        <a href="{POST}">Apply today!</a></p>"""
    portal = SimpleNamespace(url=POST, status_code=200, text=f"""
        Perimeter Institute for Theoretical Physics
        Program ID: PI-Academic Programs-{year}UNDER [#33186]
        Program Title: {year} Undergraduate Summer Programs
        Appl Deadline: {year}/01/17 23:59:59
        <a href="{POST}/apply">Apply</a> Description
        Perimeter Institute invites students for a 2-week in-person summer school in theoretical physics June 14-25.
        A paid internship is separate.""")
    cache.store_response(URL, SimpleNamespace(text=official, url=URL, status_code=200, headers={}))
    calls = []

    def get(url, **kwargs):
        assert url == POST and kwargs["allow_redirects"] is False
        calls.append(url)
        return portal

    monkeypatch.setattr(requests, "get", get)
    return cache, portal, calls


def test_403_with_live_matching_post_recovers_only_official_evidence(case):
    cache, _, calls = case
    errors = [ERROR]
    pages = recover_perimeter([], [SOURCE], cache, errors)
    assert len(pages) == 1 and pages[0].url == URL
    assert "paid internship" not in pages[0].text
    assert "Jan 17" in pages[0].text
    candidate = extract_candidate(pages[0], {})
    assert candidate and candidate.deadline == date(date.today().year + 1, 1, 17)
    assert calls == [POST] and errors == [ERROR]
    assert recover_perimeter(pages, [SOURCE], cache, errors) == []
    assert cache.stats["stale_fallbacks"] == 1


@pytest.mark.parametrize("old,new", [
    ("June 14-25", "June 14-26"), ("/01/17", "/01/18"),
    ("Undergraduate Summer Programs", "Research Internships"),
    ("#33186", "#33187"), ("/apply", "/removed"), ("Apply", "Applications closed"),
])
def test_mismatched_or_inactive_job_cannot_revive_the_school(case, old, new):
    cache, portal, _ = case
    portal.text = portal.text.replace(old, new)
    assert recover_perimeter([], [SOURCE], cache, [ERROR]) == []
    assert cache.stats["stale_fallbacks"] == 0


def test_missing_stale_ambiguous_and_external_cached_evidence_never_request_a_job(case, monkeypatch):
    cache, _, calls = case
    assert recover_perimeter([], [SOURCE], cache, [ERROR.replace("403", "404")]) == []
    entry = cache.get(URL)
    old = (datetime.now(timezone.utc) - timedelta(days=15)).isoformat()
    for item in [
        None, dict(entry, fetched_at=old), dict(entry, status_code=403),
        dict(entry, text=entry["text"] + f'<a href="{POST}1">Apply</a>'),
        dict(entry, text=entry["text"].replace(POST, POST + "?other")),
        dict(entry, text=entry["text"].replace("academicjobsonline.org", "other.example")),
    ]:
        monkeypatch.setattr(cache, "get", lambda url: item)
        assert recover_perimeter([], [SOURCE], cache, [ERROR]) == []
    assert not calls


def test_stale_notice_cannot_extend_an_expired_call(case, monkeypatch):
    cache, _, calls = case

    class AfterDeadline(date):
        @classmethod
        def today(cls):
            return date(date.today().year + 1, 1, 18)

    monkeypatch.setattr(perimeter_recovery, "date", AfterDeadline)
    assert recover_perimeter([], [SOURCE], cache, [ERROR]) == []
    assert not calls


def test_redirect_and_failed_live_confirmation_are_not_successes(case, monkeypatch):
    cache, portal, _ = case
    portal.status_code = 302
    assert recover_perimeter([], [SOURCE], cache, [ERROR]) == []

    def unavailable(*args, **kwargs):
        raise requests.Timeout

    monkeypatch.setattr(requests, "get", unavailable)
    assert recover_perimeter([], [SOURCE], cache, [ERROR]) == []
    assert cache.stats["stale_fallbacks"] == 0
