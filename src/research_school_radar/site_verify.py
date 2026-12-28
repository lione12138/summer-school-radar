"""Check the public Pages release after the publisher has pushed its commit."""

import argparse
from hashlib import sha256
import json
import re
import time

import requests

from .site_release import HOMEPAGES, PUBLIC_INDEXES
from .site_seo import SITE_URL


class DeploymentError(RuntimeError):
    """The public site has not served the expected deployment."""


def _fetch(path: str, expected: str, probe: str) -> bytes:
    url = SITE_URL + path.removesuffix("index.html")
    try:
        response = requests.get(url, params={"verify": probe}, timeout=(5, 15), allow_redirects=False)
    except requests.RequestException as exc:
        raise DeploymentError(f"{path} unavailable ({type(exc).__name__})") from exc
    if response.status_code != 200:
        raise DeploymentError(f"{path} returned HTTP {response.status_code}")
    if sha256(response.content).hexdigest() != expected:
        raise DeploymentError(f"{path} differs from the published build")
    return response.content


def verify_deployment(release_sha256: str) -> dict:
    """Pin the release to the build, including same-day redeployments."""
    if not re.fullmatch("[a-f0-9]{64}", release_sha256):
        raise ValueError("Invalid release digest")
    for attempt, delay in enumerate((0, 10, 15, 30, 45, 60, 60, 60), start=1):
        if delay:
            time.sleep(delay)
        # A new probe avoids reusing an old CDN response during propagation.
        probe = f"{release_sha256[:16]}-{time.time_ns()}"
        try:
            release = json.loads(_fetch("api/release.json", release_sha256, probe))
            # Only request known public paths, regardless of other manifest entries.
            for name in HOMEPAGES:
                _fetch(name, release["homepages"][name], probe)
            for name in PUBLIC_INDEXES:
                _fetch(name, release["indexes"][name], probe)
            return release
        except DeploymentError as exc:
            print(f"Pages check {attempt} failed. {exc}", flush=True)
            last_error = exc
    raise DeploymentError(f"Could not confirm the public release. {last_error}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-sha256", required=True)
    args = parser.parse_args()
    try:
        release = verify_deployment(args.release_sha256)
    except (DeploymentError, KeyError, ValueError) as exc:
        raise SystemExit(f"Public Pages verification failed. {exc}") from exc
    print(f"Verified three homepages and three indexes. Build {release['generated']}, "
          f"source scan {release['source_scan_date']}, snapshot {release['snapshot_commit']}.")


if __name__ == "__main__":
    main()
