from hashlib import sha256
import json
from pathlib import Path

import pytest
import requests
import responses
import yaml

from research_school_radar.site_seo import SITE_URL
from research_school_radar.site_verify import DeploymentError, verify_deployment


def digest(body):
    return sha256(body).hexdigest()


@pytest.fixture
def publication():
    public = {path: path.encode() for path in (
        "index.html", "en/index.html", "zh/index.html",
        "api/opportunities.json", "api/directory.json", "api/search.json",
    )}
    release = {
        "generated": "2026-12-29", "source_scan_date": "2026-12-28", "snapshot_commit": "a" * 40,
        "indexes": {p: digest(v) for p, v in public.items() if p.startswith("api/")},
        "homepages": {p: digest(v) for p, v in public.items() if p.endswith(".html")},
    }
    release["indexes"]["https://unexpected.invalid/"] = "f" * 64
    return public, json.dumps(release).encode()


@responses.activate
def test_cdn_catch_up_requires_one_consistent_release_including_both_languages(publication, monkeypatch):
    files, release = publication
    marker = SITE_URL + "api/release.json"
    old = json.loads(release)
    old["snapshot_commit"] = "b" * 40
    responses.get(marker, json=old)
    responses.get(marker, body=release)
    responses.get(SITE_URL + "zh/", body=b"previous page")
    for name, body in files.items():
        responses.get(SITE_URL + name.removesuffix("index.html"), body=body)
    sleeps = []
    monkeypatch.setattr("research_school_radar.site_verify.time.sleep", sleeps.append)
    assert verify_deployment(digest(release)) == json.loads(release)
    assert len(sleeps) == 2
    markers = [c.request.url for c in responses.calls if c.request.url.startswith(marker)]
    assert len(set(markers)) == len(markers) == 3
    assert all(c.request.url.startswith(SITE_URL) for c in responses.calls)


@pytest.mark.parametrize("failure", [
    {"status": 503}, {"body": requests.Timeout()}, {"body": b"stale JSON"},
    {"status": 302, "headers": {"Location": "https://unexpected.invalid/"}},
])
@responses.activate
def test_incomplete_rollout_stops_after_bounded_retries(publication, failure, monkeypatch):
    files, release = publication
    responses.get(SITE_URL + "api/release.json", body=release)
    for name, body in files.items():
        kwargs = failure if name == "api/search.json" else {"body": body}
        responses.get(SITE_URL + name.removesuffix("index.html"), **kwargs)
    sleeps = []
    monkeypatch.setattr("research_school_radar.site_verify.time.sleep", sleeps.append)
    with pytest.raises(DeploymentError, match="api/search.json"):
        verify_deployment(digest(release))
    assert 0 < sum(sleeps) < 300
    assert all(c.request.url.startswith(SITE_URL) for c in responses.calls)


def test_public_check_is_separate_from_the_writer_and_does_not_receive_credentials():
    path = Path(__file__).parents[1] / ".github/workflows/ai_scan.yml"
    jobs = yaml.safe_load(path.read_text(encoding="utf8"))["jobs"]
    publisher = jobs["build-and-publish"]
    check = jobs["verify-pages"]
    assert check["needs"] == "build-and-publish" and check["permissions"] == {"contents": "read"}
    assert "secrets." not in str(check) and "site_verify" in str(check)
    assert "release_sha256" in publisher["outputs"] and "release_sha256" in str(check)
    step = next(s for s in publisher["steps"] if s.get("id") == "publish")
    assert "!= 'audit'" in step["if"]
    assert "sha256sum site/api/release.json" in step["run"] and "--snapshot-commit" in step["run"]
