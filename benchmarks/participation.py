"""Offline December 2026 replay of payment, admission and discovery decisions."""

from contextlib import ExitStack
from datetime import date
import json
from pathlib import Path
from unittest.mock import patch

from research_school_radar import collector_ellis as ellis
from research_school_radar.discovery_filter import filter_discovery_results
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.search import SearchResult
from research_school_radar.utils import load_yaml


HERE = Path(__file__).resolve().parent


def _extract(row, profile, reference):
    if "listing" in row:
        listing = row["listing"]
        c = ellis._ellis_candidate("ELLIS Winter School", row["url"], "Brunico", listing,
                                   ellis._ELLIS_DATE.search(listing), [], profile)
        if c:
            pages = {row["url"]: {"text": row["body"]}}
            with patch.object(ellis, "_page_data_for_urls", return_value=pages):
                ellis._enrich_ellis_deadlines([c])
        return c
    source = Source(row["id"], row["url"], "1", "global", "school")
    title = "Research Summer School"
    page = Page(row["url"], title, f"{title}. In-person. {row['body']}", "", source, reference)
    return extract_candidate(page, profile, as_of=reference)


def _discovery(capture):
    rows = capture["results"]
    results = [SearchResult(r["title"], r["url"], "", "") for r in rows]
    filtered = filter_discovery_results(results, today=date.fromisoformat(capture["captured"]))
    targets = {r["url"] for r in rows if r["target"]}
    accepted = {r.url for r in filtered.accepted}
    return {
        "input": len(results), "targets": len(targets), "retained": len(targets & accepted),
        "missed": sorted(targets - accepted), "unexpected": sorted(accepted - targets),
    }


def evaluate():
    gold = json.loads((HERE / "participation-2026-12.json").read_text(encoding="utf-8"))
    reference = date.fromisoformat(gold["as_of"])
    profile = load_yaml(HERE.parent / "config" / "profile.yaml")

    class FrozenDate(date):
        @classmethod
        def today(cls):
            return reference

    correct = {"fee_eur": 0, "support": 0, "tier": 0, "onsite": 0}
    errors = {}
    with ExitStack() as stack:
        for module in ("collector_ellis", "date_extraction", "extract", "filter", "models", "publication"):
            stack.enter_context(patch(f"research_school_radar.{module}.date", FrozenDate))
        for row in gold["cases"]:
            c = _extract(row, profile, reference)
            if not c:
                errors[row["id"]] = "not extracted"
                continue
            apply_hard_filters(c, profile)
            actual = {
                "fee_eur": c.fee_eur, "support": financial_terms(c).support_status,
                "tier": public_tier(c) or "withheld",
                "onsite": c.deadline.isoformat() if c.deadline_status == "open" and c.deadline else c.deadline_status,
            }
            for field in correct:
                expected = row["expected"][field]
                if actual[field] == expected:
                    correct[field] += 1
                else:
                    errors.setdefault(row["id"], {})[field] = {"expected": expected, "actual": actual[field]}
    return {"as_of": gold["as_of"], "cases": len(gold["cases"]), "correct": correct, "errors": errors,
            "discovery": _discovery(gold["discovery"])}


if __name__ == "__main__":
    print(json.dumps(evaluate(), ensure_ascii=False, indent=2))
