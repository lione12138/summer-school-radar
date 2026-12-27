from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from .run_date import current_date
from .atomic_io import write_text_atomic
from .models import Source
from .source_history import source_history


DEFAULT_MIN_SOURCE_SUCCESS_RATIO = 0.70
SCAN_MANIFEST_SCHEMA_VERSION = 1


class ScanHealthError(RuntimeError):
    """Raised when a source scan is too incomplete to replace public data."""


@dataclass(frozen=True, slots=True)
class SourceCoverage:
    attempted: int
    succeeded: int
    deferred: int = 0

    @property
    def failed(self) -> int:
        return max(0, self.attempted - self.succeeded)

    @property
    def success_ratio(self) -> float:
        if self.attempted <= 0:
            return 1.0
        return min(max(self.succeeded / self.attempted, 0.0), 1.0)

    @property
    def configured(self) -> int:
        return self.attempted + self.deferred

    def require_healthy(
        self,
        minimum: float = DEFAULT_MIN_SOURCE_SUCCESS_RATIO,
        *,
        allow_empty: bool = False,
    ) -> None:
        threshold = min(max(float(minimum), 0.0), 1.0)
        if self.attempted <= 0:
            if allow_empty:
                return
            raise ScanHealthError(
                "No configured sources were attempted; refusing to replace the last successful snapshot."
            )
        # A skipped attempt reduces network traffic, never the publication gate.
        ratio = self.succeeded / self.configured
        if ratio < threshold:
            raise ScanHealthError(
                "Source coverage is too low to replace the last successful snapshot: "
                f"{self.succeeded}/{self.configured} ({ratio:.0%}) succeeded; "
                f"minimum is {threshold:.0%}."
            )

    def to_dict(self) -> dict[str, int | float | None]:
        return {
            "attempted": self.attempted,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "success_ratio": round(self.success_ratio, 4),
            "configured": self.configured,
            "deferred": self.deferred,
            "configured_success_ratio": round(self.succeeded / self.configured, 4) if self.configured else None,
        }


def full_scan_manifest(
    *,
    coverage: SourceCoverage,
    http_cache_stats: Mapping[str, int],
    extracted_candidates: int,
    published_candidates: int,
    semantic_enabled: bool,
    llm_enabled: bool,
    discovery_enabled: bool = False,
    discovery_provider: str = "serper",
    discovery_stats: Mapping[str, int] | None = None,
    source_health: list[Mapping[str, Any]] | None = None,
    offline_sample: bool = False,
) -> dict[str, Any]:
    payload = {
        "schema_version": SCAN_MANIFEST_SCHEMA_VERSION,
        "generated": current_date(date.today).isoformat(),
        "mode": "offline-sample" if offline_sample else "full",
        "healthy": not offline_sample,
        "source_coverage": {**coverage.to_dict(), "success_ratio": None} if offline_sample else coverage.to_dict(),
        "http_cache": {str(key): int(value) for key, value in http_cache_stats.items()},
        "candidates": {
            "extracted": int(extracted_candidates),
            "published_snapshot": int(published_candidates),
        },
        "ai": {
            "semantic_enabled": bool(semantic_enabled),
            "llm_extraction_enabled": bool(llm_enabled),
            "broad_discovery_enabled": bool(discovery_enabled),
            "broad_discovery_provider": discovery_provider,
            "refinement_provider": "brave",
        },
    }
    if discovery_stats is not None:
        payload["ai"]["broad_discovery"] = {
            str(key): max(0, int(value)) for key, value in discovery_stats.items()
        }
    if source_health is not None:
        payload["source_health"] = [dict(item) for item in source_health]
    return payload


def status_refresh_manifest(previous: object) -> dict[str, Any]:
    previous_full_scan = _latest_full_scan(previous)
    return {
        "schema_version": SCAN_MANIFEST_SCHEMA_VERSION,
        "generated": current_date(date.today).isoformat(),
        "mode": "status-refresh",
        "source_scan": previous_full_scan,
    }


def build_source_health(
    *,
    attempted_names: list[str],
    succeeded_names: set[str],
    stale_names: set[str] | None = None,
    previous: object,
    generated: str | None = None,
    sources: list[Source] | None = None,
) -> list[dict[str, Any]]:
    generated = generated or current_date(date.today).isoformat()
    registered = {s.name: s for s in sources or []}
    previous_by_name = source_history(
        sources if sources is not None else ({"name": n} for n in attempted_names), _latest_full_scan(previous)
    )
    records: list[dict[str, Any]] = []
    for name in dict.fromkeys(str(value) for value in attempted_names if str(value).strip()):
        stale = stale_names is not None and name in stale_names
        succeeded = name in succeeded_names and not stale
        prior = previous_by_name.get(name, {})
        source = registered.get(name)
        identity = {}
        if source and source.health_id:
            identity = {"health_id": source.health_id, "source_url": source.url}
            if prior.get("previous_names"):
                identity["previous_names"] = prior["previous_names"]
        records.append(
            {
                "name": name,
                **identity,
                **({"stale_if_error": True} if stale else {}),
                "status": "healthy" if succeeded else "failed",
                "last_attempt": generated,
                "last_success": generated if succeeded else prior.get("last_success"),
                "consecutive_failures": 0
                if succeeded
                else int(prior.get("consecutive_failures", 0)) + 1,
            }
        )
    return records


def _latest_full_scan(value: object) -> dict[str, Any] | None:
    current = value
    for _ in range(32):
        if not isinstance(current, dict):
            return None
        if current.get("mode") == "full":
            return current
        current = current.get("source_scan")
    return None


def load_scan_manifest(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def write_scan_manifest(path: Path, payload: Mapping[str, Any]) -> None:
    write_text_atomic(path, json.dumps(dict(payload), ensure_ascii=False, indent=2) + "\n")
