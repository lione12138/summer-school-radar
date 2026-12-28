"""Finalize a built site for publication, without modifying the scan snapshots."""

import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .atomic_io import write_text_atomic
from .site_freshness import latest_full_scan
from .site_seo import SITE_URL


_HASH = re.compile(r"-[a-f0-9]{16}(?=\.(?:js|css)$)")
_ASSET = re.compile(
    r"""(?P<head>\s(?:href|src)\s*=\s*["']"""
    rf"""(?:(?:\.\.?/)*|/|{re.escape(urlsplit(SITE_URL).path)}|{re.escape(SITE_URL)}))"""
    r"""(?P<asset>assets/(?:css|js)/[\w.-]+\.(?:css|js))(?=["'?#])"""
)


def _compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _previous_file(root: Path, relative: str) -> Path | None:
    """Only regular files at the expected path. Never follow links in the Pages checkout."""
    path = root / relative
    try:
        if path.is_file() and path.resolve(strict=True) == root.resolve(strict=True) / relative:
            return path
    except (OSError, RuntimeError):
        pass
    return None


def _previous_assets(previous: Path) -> dict:
    manifest = _previous_file(previous, "api/release.json")
    if not manifest:
        return {}
    try:
        data = json.loads(manifest.read_bytes())
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict) and data.get("schema_version") == 1 and isinstance(data.get("assets"), dict):
        return data["assets"]
    return {}


def _fingerprint_assets(site: Path, previous: Path) -> tuple[dict[str, str], list[str]]:
    assets = {}
    retained = []
    old = _previous_assets(previous)
    # Traverse the current build only. An old release cannot nominate a new
    # script, a data file, or a path outside the current static CSS/JS tree.
    for kind in ("css", "js"):
        for source in sorted((site / "assets" / kind).glob(f"*.{kind}")):
            if _HASH.search(source.name) or not source.is_file():
                continue
            key = source.relative_to(site).as_posix()
            content = source.read_bytes()
            prefix = key.removesuffix(source.suffix) + "-"
            name = prefix + sha256(content).hexdigest()[:16] + source.suffix
            (site / name).write_bytes(content)
            assets[key] = name
            candidate = old.get(key)
            if not isinstance(candidate, str) or candidate == name:
                continue
            if not re.fullmatch(re.escape(prefix) + "[a-f0-9]{16}" + re.escape(source.suffix), candidate):
                continue
            prior = _previous_file(previous, candidate)
            if prior:
                raw = prior.read_bytes()
                if candidate == prefix + sha256(raw).hexdigest()[:16] + source.suffix:
                    (site / candidate).write_bytes(raw)
                    retained.append(candidate)
    return assets, retained


def _rewrite_pages(site: Path, assets: dict[str, str]) -> None:
    # Preserve the original HTML serialization, including JSON-LD and inline
    # scripts. Retained edition pages may refer to a previous fingerprint.
    def replace(match: re.Match) -> str:
        path = match["asset"]
        return match["head"] + assets.get(_HASH.sub("", path), path)

    for page in site.rglob("*.html"):
        content = page.read_text(encoding="utf-8")
        rewritten = _ASSET.sub(replace, content)
        if rewritten != content:
            write_text_atomic(page, rewritten)


def _programme_index(catalogue: dict) -> dict:
    rows = []
    for record in catalogue["programmes"]:
        row = dict(record)
        latest = row.pop("latest_edition")
        latest_id = latest["id"] if latest else None
        ids = {edition["id"] for edition in row["editions"]}
        if (ids or latest_id is not None) and latest_id not in ids:
            raise ValueError(f"Invalid latest edition for programme {row['id']}")
        row["latest_edition_id"] = latest_id
        rows.append(row)
    return {**catalogue, "schema_version": 1, "programmes": rows,
            "_canonical": SITE_URL + "api/programme-index.json"}


def _verified_scan_date(source_manifest: Path, generated: str) -> str:
    """A fresh deadline rebuild may be newer than both of its source snapshots."""
    scan = latest_full_scan(json.loads(source_manifest.read_bytes()))
    if not scan or scan.get("healthy") is not True or scan.get("published", True) is not True:
        raise ValueError("Expected a healthy production source scan")
    try:
        candidates = json.loads(source_manifest.with_name("latest_candidates.json").read_bytes())
        scanned = date.fromisoformat(scan["generated"])
        if scanned.isoformat() == candidates["generated"] == scan["generated"] and scanned <= date.fromisoformat(generated):
            return scanned.isoformat()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError("Missing or invalid candidate snapshot or source scan date") from exc
    raise ValueError("Candidate snapshot, source scan and build dates are inconsistent")


HOMEPAGES = ("index.html", "en/index.html", "zh/index.html")
PUBLIC_INDEXES = ("api/opportunities.json", "api/directory.json", "api/search.json")


def prepare_release(
    site_dir: Path, previous: Path, previous_commit: str, source_manifest: Path, *, snapshot_commit: str | None = None,
) -> dict:
    """Link only this release's data to the last published catalogue and commit."""
    if not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", previous_commit):
        raise ValueError("Expected the full previous Git commit hash")
    if snapshot_commit is not None and not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", snapshot_commit):
        raise ValueError("Expected the full snapshot commit hash")
    api = site_dir / "api"
    catalogue_file = api / "programmes.json"
    catalogue = json.loads(catalogue_file.read_bytes())
    prior = _previous_file(previous, "api/programmes.json")
    programme_index = _programme_index(catalogue)
    scanned = _verified_scan_date(source_manifest, catalogue.get("generated", ""))
    compact = api / "programme-index.json"
    write_text_atomic(compact, _compact(programme_index))
    assets, retained = _fingerprint_assets(site_dir, previous)
    _rewrite_pages(site_dir, assets)
    indexes = {}
    for path in sorted((site_dir / "assets" / "data").glob("*.json")):
        if re.fullmatch(r"[\w-]+-[a-f0-9]{16}\.json", path.name):
            digest = _digest(path)
            if not path.name.endswith(f"-{digest[:16]}.json"):
                raise ValueError(f"Index fingerprint mismatch: {path.name}")
            indexes[path.relative_to(site_dir).as_posix()] = digest
    for path in PUBLIC_INDEXES:
        if (site_dir / path).is_file():
            indexes[path] = _digest(site_dir / path)
    release = {
        "schema_version": 1,
        "generated": catalogue["generated"],
        "source_scan_date": scanned,
        "snapshot_commit": snapshot_commit,
        "homepages": {name: _digest(site_dir / name) for name in HOMEPAGES},
        "previous_commit": previous_commit,
        "previous_catalogue_sha256": _digest(prior) if prior else None,
        "catalogue_sha256": _digest(catalogue_file),
        "programme_index_sha256": _digest(compact),
        "assets": assets,
        "retained_assets": retained,
        "indexes": indexes,
    }
    write_text_atomic(api / "release.json", _compact(release))
    return release


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-dir", type=Path, required=True)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--previous-commit", required=True)
    parser.add_argument("--source-manifest", type=Path, required=True)
    parser.add_argument("--snapshot-commit", help="Git revision that last updated the source snapshots")
    args = parser.parse_args()
    release = prepare_release(**vars(args))
    print(f"Prepared {len(release['assets'])} static assets and {len(release['indexes'])} data indexes")


if __name__ == "__main__":
    main()
