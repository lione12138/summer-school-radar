"""Only a valid new fetch may rescue a stale registry entry."""
from collections import Counter
from dataclasses import replace
from datetime import date

import pytest
import requests

from research_school_radar import collect
from research_school_radar.http_cache import HttpCache, get_with_cache
from research_school_radar.models import Source
from research_school_radar.run_date import current_date, evaluation_date


def source(n):
    return Source(str(n), f"https://{n}.example.edu/schools", "1", "global", "listing")


def response(url, status=200, title="Current call"):
    r = requests.Response()
    r.url, r.status_code = url, status
    r.encoding = "utf-8"
    r._content = f"<html><title>{title}</title></html>".encode()
    return r


def seed(cache, *items, etag=True):
    for s in items:
        r = response(s.url, title="Old call")
        if etag:
            r.headers["ETag"] = '"v1"'
        cache.store_response(s.url, r)


@pytest.mark.parametrize("content_type,expected", [
    ("text/html", "utf-8"), ("text/html; charset=iso-8859-1", "ISO-8859-1"), ("text/plain", "ISO-8859-1"),
])
def test_html_charset_only_corrects_an_implicit_latin1_default(content_type, expected):
    r = response(source(1).url)
    r.headers["Content-Type"] = content_type
    r.encoding = "ISO-8859-1"
    r._content = '<meta charset="utf-8"><p>June 1 – July 31</p>'.encode()
    get_with_cache(r.url, request_get=lambda *a, **kw: r, headers={}, timeout=5, cache=None)
    assert r.encoding == expected


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "sleep", lambda _: None)
    return HttpCache(tmp_path / "cache")


@pytest.mark.parametrize("workers", [1, 6])
def test_interrupted_entries_rechecked_after_other_sources_in_registry_order(cache, monkeypatch, workers):
    items = [source(i) for i in range(5)]
    seed(cache, *items)
    attempts = Counter()
    day = date(2026, 12, 25)

    def fetch(url, *, headers, timeout):
        assert current_date() == day and headers["If-None-Match"] == '"v1"'
        attempts[url] += 1
        if url == items[0].url:
            return response(url)
        if attempts[url] == 1:
            if url == items[1].url:
                raise requests.exceptions.SSLError("[SSL: UNEXPECTED_EOF_WHILE_READING]")
            if url == items[2].url:
                raise requests.ReadTimeout("read timeout")
            if url == items[3].url:
                raise requests.exceptions.ProxyError("RemoteDisconnected")
            raise requests.ConnectionError("connection aborted")
        assert len(attempts) == len(items)
        return response(url, 304 if url == items[1].url else 200)

    monkeypatch.setattr(requests, "get", fetch)
    with evaluation_date(day):
        pages, errors = collect.collect_sources(items, max_workers=workers, http_cache=cache)
    assert not errors and [p.source for p in pages] == items
    assert [p.title for p in pages] == ["Current call", "Old call", "Current call", "Current call", "Current call"]
    assert not any(p.stale_if_error for p in pages)
    assert cache.stats["source_rechecks"] == cache.stats["sources_recovered"] == 4
    assert cache.stats["requests"] == 9 and cache.stats["hits_304"] == 1


@pytest.mark.parametrize("heading", ["Verify your browser", "Browser Verification | University IT", "Just a moment..."])
def test_200_challenge_cannot_replace_a_valid_source_or_trigger_a_retry(cache, monkeypatch, heading):
    item = source("blocked")
    seed(cache, item)
    challenge = response(item.url, title=heading)
    challenge._content += b"<p>Running browser verification... JavaScript required</p>"
    challenge.headers["ETag"] = '"challenge"'
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: challenge)
    pages, errors = collect.collect_sources([item], 1, http_cache=cache)
    assert not pages and len(errors) == 1 and "access challenge" in errors[0]
    assert cache.stats["requests"] == cache.stats["stores"] == 1
    assert cache.stats["stale_fallbacks"] == 0
    assert cache.get(item.url)["etag"] == '"v1"'
    assert "Old call" in cache.get(item.url)["text"]


def test_challenge_in_legacy_cache_cannot_be_revalidated_by_304(cache, monkeypatch):
    item = source("legacy")
    previous = response(item.url, title="Human verification")
    previous.headers["ETag"] = '"invalid"'
    cache.store_response(item.url, previous)
    monkeypatch.setattr(requests, "get", lambda *args, **kw: response(item.url, 304))
    monkeypatch.setattr(cache, "touch", lambda *_: pytest.fail("renewed a failed response"))
    with pytest.raises(ValueError, match="access challenge"):
        collect.fetch_source(item, http_cache=cache)
    assert cache.stats["hits_304"] == 0


def test_real_call_with_browser_advice_still_counts(cache, monkeypatch):
    item = source("live")
    page = response(item.url, title="Digital Research Summer School")
    page._content += b"<p>Verify your browser before you submit the application.</p>"
    monkeypatch.setattr(requests, "get", lambda *args, **kw: page)
    assert collect.fetch_source(item, http_cache=cache).title == "Digital Research Summer School"
    assert cache.stats["stores"] == 1


@pytest.mark.parametrize("failure", [
    requests.exceptions.SSLError("certificate verify failed"),
    requests.exceptions.SSLError("unsupported protocol"),
    requests.exceptions.ProxyError("Tunnel connection failed: 403 Forbidden"),
    requests.ConnectionError("certificate mismatch"),
    requests.ConnectionError("rejected", response=response("https://blocked.example", 403)),
    requests.TooManyRedirects(), 403, 405, 429, 503,
])
def test_no_rechecks_for_http_tls_or_policy_failures(cache, monkeypatch, failure):
    item = source("main")
    seed(cache, item)
    cache.response_on_error(item.url, reason="earlier unrelated failure", retryable=True)

    def fetch(url, **kwargs):
        if isinstance(failure, Exception):
            raise failure
        return response(url, failure)

    monkeypatch.setattr(requests, "get", fetch)
    pages, errors = collect.collect_sources([item], http_cache=cache)
    assert cache.stats["requests"] == 1 and "source_rechecks" not in cache.stats
    if failure in (403, 405):
        assert errors and not pages
    else:
        assert pages[0].stale_if_error and not errors


@pytest.mark.parametrize("status", [304, 403, 429, 503, None])
def test_failed_revalidation_never_marks_stale_body_as_fresh(cache, monkeypatch, status):
    item = source("example")
    seed(cache, item, etag=False)
    before = cache._path(item.url).stat().st_mtime_ns

    def fetch(url, **kwargs):
        if cache.stats["requests"] == 1 or status is None:
            raise requests.ConnectTimeout()
        return response(url, status)

    monkeypatch.setattr(requests, "get", fetch)
    pages, errors = collect.collect_sources([item], http_cache=cache)
    assert cache.stats["requests"] == 2 and cache.stats["source_rechecks"] == 1
    assert not cache.stats["sources_recovered"]
    assert cache._path(item.url).stat().st_mtime_ns == before
    if status in (304, 403):
        assert errors and not pages
    else:
        assert not errors and pages[0].stale_if_error


def test_rechecks_limited_by_batch_host_and_discovery_boundary(cache, monkeypatch):
    items = [replace(source(0), layer="discovery"), source(1),
             replace(source(1), name="same host", url=source(1).url + "/other"), source(2), source(3)]
    seed(cache, *items)
    attempts = Counter()

    def fetch(url, **kwargs):
        attempts[url] += 1
        raise requests.ReadTimeout()

    monkeypatch.setattr(collect, "MAX_SOURCE_RECHECKS", 2)
    monkeypatch.setattr(requests, "get", fetch)
    pages, errors = collect.collect_sources(items, http_cache=cache)
    assert not errors and all(p.stale_if_error for p in pages)
    assert [attempts[s.url] for s in items] == [1, 2, 1, 2, 1]
    assert cache.stats["source_rechecks"] == 2


def test_no_recheck_on_cold_cache_or_single_link_fetch(cache, monkeypatch):
    item = source(1)

    def fetch(url, **kwargs):
        raise requests.ReadTimeout()

    monkeypatch.setattr(requests, "get", fetch)
    pages, errors = collect.collect_sources([item], http_cache=cache)
    assert errors and not pages
    seed(cache, item)
    assert collect.fetch_source(item, http_cache=cache).stale_if_error
    assert cache.stats["requests"] == 2 and "source_rechecks" not in cache.stats


def html_response(url, content, *, content_type="text/html"):
    r = response(url)
    r.headers["Content-Type"] = content_type
    r.headers["ETag"] = '"html-v1"'
    r.encoding = requests.utils.get_encoding_from_headers(r.headers)
    r._content = content
    return r


@pytest.mark.parametrize("meta", [
    '<meta charset="utf-8">',
    '<META CHARSET=UTF-8>',
    '<meta http-equiv="Content-Type" content="text/html; charset=UTF-8">',
])
def test_html_encoding_persists_across_conditional_request_and_recheck(cache, monkeypatch, meta):
    item = source(1)
    title = "Université d’été – 注册费 €250"
    content = f"<html><head>{meta}<title>{title}</title></head></html>"
    original = html_response(item.url, content.encode())
    assert original.encoding == "ISO-8859-1" and title not in original.text
    headers_seen = []

    def fetch(url, *, headers, timeout):
        headers_seen.append(headers.get("If-None-Match"))
        if len(headers_seen) == 1:
            return original
        if len(headers_seen) == 2:
            raise requests.ReadTimeout("read timed out")
        return response(url, 304)

    monkeypatch.setattr(requests, "get", fetch)
    assert collect.fetch_source(item, http_cache=cache).title == title
    pages, errors = collect.collect_sources([item], http_cache=cache)
    assert headers_seen == [None, '"html-v1"', '"html-v1"']
    assert not errors and pages[0].title == title and not pages[0].stale_if_error
    assert cache.response_from_cache(item.url).text == content
    assert cache.stats["hits_304"] == cache.stats["stores"] == cache.stats["sources_recovered"] == 1


@pytest.mark.parametrize(("content_type", "content"), [
    ("text/html; charset=ISO-8859-1", b'<meta charset="utf-8">Price: \xc2\xa3'),
    ("text/html; CHARSET=windows-1252", b'<meta charset=utf-8>Price: \xc2\xa3'),
    ("text/html", b'<meta charset="utf-8">Universit\xe9'),
    ("text/html", b'<meta charset="windows-1252">Price: \xc2\xa3'),
    ("text/html", b"<title>Price: \xc2\xa3</title>"),
    ("text/plain", b"<meta charset=utf-8>Price: \xc2\xa3"),
    ("text/html", b" " * 1024 + b"<meta charset=utf-8>Price: \xc2\xa3"),
])
def test_fallback_encoding_is_not_guessed_or_used_on_invalid_utf8(cache, content_type, content):
    item = source(1)
    original = html_response(item.url, content, content_type=content_type)
    expected, encoding = original.text, original.encoding
    result = get_with_cache(item.url, headers={}, timeout=1, cache=cache, request_get=lambda *a, **kw: original)
    assert original.encoding == encoding
    assert result.text == expected and cache.response_from_cache(item.url).text == expected
