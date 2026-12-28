from hashlib import sha256
import json
import sys

import pytest

from research_school_radar.site_release import main, prepare_release
from research_school_radar.site_seo import SITE_URL


COMMIT = "1234567890abcdef" * 2 + "12345678"


def _write(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((data if isinstance(data, str) else json.dumps(data)).encode())
    return path


def _digest(path):
    return sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def build(tmp_path):
    site, previous = tmp_path / "site", tmp_path / "_pages"
    scan = _write(tmp_path, "latest_scan_manifest.json", {
        "mode": "status-refresh", "generated": "2027-02-10",
        "source_scan": {"mode": "full", "healthy": True, "generated": "2027-02-08", "diagnostics": "private"},
    })
    _write(tmp_path, "latest_candidates.json", {"generated": "2027-02-08"})
    edition = {"id": "edition:2", "title": "Summer school · 研究暑校"}
    _write(site, "api/programmes.json", {
        "schema_version": 1, "_license": "CC BY 4.0", "generated": "2027-02-10",
        "programmes": [{"id": "school", "editions": [edition, {"id": "edition:1"}], "latest_edition": edition}],
    })
    _write(site, "assets/js/i18n-boot.js", "/* 中文 */\r\n")
    _write(site, "assets/css/base.css", "body { color: red }")
    for section in ("", "en/", "zh/"):
        _write(site, section + "index.html", f'<script src="assets/js/i18n-boot.js"></script>{section}')
    return site, previous, COMMIT, scan


@pytest.mark.parametrize("change", [
    {"healthy": False}, {"healthy": "true"}, {"published": False}, {"mode": "quota_audit"},
    {"generated": "2027-02-09"}, {"generated": "invalid"}, {"generated": "2027-02-11"},
])
def test_release_requires_a_matching_healthy_scan_before_writing_assets(build, change):
    site, _, _, scan = build
    metadata = json.loads(scan.read_bytes())
    metadata["source_scan"].update(change)
    scan.write_text(json.dumps(metadata))
    if change.get("generated") in {"2027-02-11", "invalid"}:
        _write(scan.parent, "latest_candidates.json", change)
    with pytest.raises(ValueError, match="source scan"):
        prepare_release(*build)
    assert not (site / "api/release.json").exists()
    assert not (site / "api/programme-index.json").exists()


def test_cli_updates_all_local_asset_links_and_preserves_originals(build, monkeypatch):
    site, previous, commit, scan = build
    _write(site, "index.html", '<link href="assets/css/base.css?v=3"><script src="assets/js/i18n-boot.js"></script>')
    _write(site, "404.html", f'<script src="{SITE_URL}assets/js/i18n-boot.js"></script>')
    old = _write(site, "en/opportunities/old.html", """
      <script src='../../assets/js/i18n-boot-1234567890abcdef.js'></script>
      <link href="../../assets/css/base-abcdef0000001234.css">
      <link href="https://outside.example/assets/css/base.css">
      <p>assets/css/base.css</p>""")
    source = "assets/js/i18n-boot.js"
    before = (site / source).read_bytes()
    monkeypatch.setattr(sys, "argv", [
        "site_release", "--site-dir", str(site), "--previous", str(previous),
        "--previous-commit", commit, "--source-manifest", str(scan),
    ])
    main()
    manifest = json.loads((site / "api/release.json").read_bytes())
    hashed = manifest["assets"][source]
    assert hashed == f"assets/js/i18n-boot-{sha256(before).hexdigest()[:16]}.js"
    assert (site / source).read_bytes() == (site / hashed).read_bytes() == before
    assert manifest["previous_catalogue_sha256"] is None and manifest["retained_assets"] == []
    assert SITE_URL + hashed in (site / "404.html").read_text()
    css = manifest["assets"]["assets/css/base.css"]
    assert css + "?v=3" in (site / "index.html").read_text()
    html = old.read_text()
    assert f"../../{css}" in html and f"../../{hashed}" in html
    assert "https://outside.example/assets/css/base.css" in html and "<p>assets/css/base.css</p>" in html
    assert prepare_release(*build) == manifest
    assert old.read_text() == html


def test_release_records_snapshot_revision_and_final_homepage_content(build):
    site = build[0]
    revision = "a" * 40
    expected = _digest(site / "en/index.html")
    release = prepare_release(*build, snapshot_commit=revision)
    assert release["snapshot_commit"] == revision
    assert release["homepages"] == {
        path: _digest(site / path) for path in ("index.html", "en/index.html", "zh/index.html")
    }
    assert release["homepages"]["en/index.html"] != expected
    with pytest.raises(ValueError, match="snapshot commit"):
        prepare_release(*build, snapshot_commit="HEAD")


def test_public_index_references_editions_and_anchors_release_to_previous_catalogue(build):
    site, previous, commit, _ = build
    prior = _write(previous, "api/programmes.json", {"programmes": [{"id": "removed"}]})
    api = _write(site, "api/directory.json", {"rows": []})
    key = f"assets/data/directory-{_digest(api)[:16]}.json"
    _write(site, key, {"rows": []})
    catalogue = site / "api/programmes.json"
    original = catalogue.read_bytes()
    release = prepare_release(*build)
    assert release["generated"] == "2027-02-10" and release["source_scan_date"] == "2027-02-08"
    assert release["previous_commit"] == commit and release["previous_catalogue_sha256"] == _digest(prior)
    assert release["catalogue_sha256"] == sha256(original).hexdigest()
    assert catalogue.read_bytes() == original
    assert release["indexes"] == {"api/directory.json": _digest(api), key: _digest(api)}
    assert "private" not in json.dumps(release)
    path = site / "api/programme-index.json"
    assert release["programme_index_sha256"] == _digest(path)
    index = json.loads(path.read_bytes())
    assert index["_canonical"] == SITE_URL + "api/programme-index.json"
    assert index["_license"] == "CC BY 4.0"
    row, = index["programmes"]
    assert "latest_edition" not in row and row["latest_edition_id"] == row["editions"][0]["id"]
    assert row["editions"] == json.loads(original)["programmes"][0]["editions"]


def test_only_valid_previous_fingerprints_of_current_styles_and_scripts_survive(build):
    site, previous, _, _ = build
    old_css = "p { color: navy }"
    old_name = f"assets/css/base-{sha256(old_css.encode()).hexdigest()[:16]}.css"
    _write(previous, old_name, old_css)
    fake = "assets/js/i18n-boot-0000000000000000.js"
    _write(previous, fake, "hash mismatch")
    _write(previous, "assets/data/old.json", {"hidden": "record"})
    _write(previous, "api/release.json", {
        "schema_version": 1, "retained_assets": ["assets/css/even-older.css"],
        "assets": {"assets/js/i18n-boot.js": fake, "assets/css/base.css": old_name,
                   "assets/data/old.json": "assets/data/old.json", "outside.js": "../outside.js"},
    })
    release = prepare_release(*build)
    assert release["retained_assets"] == [old_name]
    assert (site / old_name).read_text() == old_css
    assert not (site / fake).exists() and not (site / "assets/data/old.json").exists()


@pytest.mark.parametrize("candidate", [
    "../secret.js", "assets/js/../../secret.js", "assets/js/other-0000000000000000.js",
    "assets/data/records.json", "C:/not-public.js", ["invalid"],
])
def test_prior_release_does_not_control_copy_paths(build, candidate):
    site, previous, _, _ = build
    _write(previous, "secret.js", "private")
    _write(previous, "api/release.json", {"schema_version": 1, "assets": {"assets/js/i18n-boot.js": candidate}})
    assert prepare_release(*build)["retained_assets"] == []
    assert not (site / "secret.js").exists()


def test_broken_references_or_data_hashes_block_release(build):
    site, *_ = build
    _write(site, "assets/data/sources-0000000000000000.json", [])
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        prepare_release(*build)
    _write(site, "api/programmes.json", {
        "programmes": [{"id": "broken", "editions": [], "latest_edition": {"id": "missing"}}],
    })
    with pytest.raises(ValueError, match="Invalid latest edition"):
        prepare_release(*build)
    assert not (site / "api/release.json").exists()
