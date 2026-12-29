"""Offline, fixed-date extraction/publication benchmark; no search or LLM calls."""
import argparse
from dataclasses import replace
from datetime import date
import json
from pathlib import Path

from bs4 import BeautifulSoup

from .extract import extract_candidate
from .candidate_io import candidate_to_dict
from .filter import apply_hard_filters
from .models import Page, Source
from .publication import DIRECTORY_MAX_FEE_EUR_PER_DAY, fee_per_day, public_tier
from .rank import canonical_url
from .run_date import evaluation_date
from .utils import load_yaml


def _replay(page: Page, profile: dict, day: date) -> tuple[dict, dict]:
    skips = {}
    with evaluation_date(day):
        record = extract_candidate(page, profile, as_of=day, skips=skips)
        if not record:
            return {"as_of": day.isoformat(), "found": False, "published": False, "tier": "",
                    "extraction_blockers": skips.get(page.source.name) or ["unattributed"]}, {}
        row = apply_hard_filters(record, profile)
        tier = public_tier(row)
        daily = fee_per_day(row) if row.fee_eur is not None and row.duration_days else None
        return {
            "as_of": day.isoformat(), "found": True, "published": bool(tier), "tier": tier,
            "extraction_blockers": [], "failed_hard_conditions": row.failed_hard_conditions,
            "deadline": row.deadline.isoformat() if row.deadline else None,
            "deadline_evidence": row.deadline_evidence, "deadline_status": row.deadline_status,
            "fee_eur_per_day": daily, "over_daily_limit": daily is not None and daily > DIRECTORY_MAX_FEE_EUR_PER_DAY,
        }, candidate_to_dict(record)


def evaluate(gold_path: Path, profile: dict) -> dict:
    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    reference = date.fromisoformat(gold["as_of"])

    results = []
    with evaluation_date(reference):
        for case in gold["cases"]:
            html = (gold_path.parent / case["html"]).read_text(encoding="utf-8")
            soup = BeautifulSoup(html, "html.parser")
            for node in soup(["script", "style", "noscript"]):
                node.decompose()
            source = Source(case["title"], case["url"], case["source_layer"], "global", "research_training_provider")
            page = Page(case["url"], soup.title.get_text(" ", strip=True) if soup.title else case["title"],
                        soup.get_text(" ", strip=True), html, source, reference)
            result, actual_fields = _replay(page, profile, reference)
            # Capture-day eligibility is diagnostic only. Never move the
            # scoring date or rewrite the expected result of an expired call.
            if case["kind"] == "official_capture" and case["expected_publish"] and case.get("captured_at"):
                captured = date.fromisoformat(case["captured_at"][:10])
                result["capture_day"], _ = _replay(replace(page, fetched_at=captured), profile, captured)
            field_errors = [field for field, expected_value in case.get('expected_fields', {}).items()
                            if actual_fields.get(field) != expected_value]
            results.append({"id": case["id"], **result,
                            "expected_found": case["expected_found"], "expected_publish": case["expected_publish"],
                            "kind": case["kind"], "field_errors": field_errors})
    expected = sum(r["expected_publish"] for r in results)
    tp = sum(r["published"] and r["expected_publish"] for r in results)
    fp = sum(r["published"] and not r["expected_publish"] for r in results)
    known = sum(r["expected_found"] for r in results)
    found = sum(r["found"] and r["expected_found"] for r in results)
    publication_misses = [r["id"] for r in results if r["expected_publish"] and not r["published"]]
    return {"as_of": gold["as_of"], "cases": len(results), "known_pages": known,
            "field_errors": sum(len(r['field_errors']) for r in results),
            "found": found, "extraction_recall": found / known if known else 0,
            "eligible": expected, "correctly_published": tp, "false_positives": fp,
            "publication_precision": tp / (tp + fp) if tp + fp else None,
            "publication_recall": tp / expected if expected else None,
            "misses": publication_misses, "publication_misses": publication_misses,
            "extraction_misses": [r["id"] for r in results if r["expected_found"] and not r["found"]],
            "deadline_label_conflicts": [r["id"] for r in results if r["expected_publish"]
                                         and r.get("deadline") and r["deadline"] < reference.isoformat()
                                         and r["deadline_evidence"] and r["deadline_status"] == "closed"],
            "results": results}


def evaluate_discovery(gold_path: Path, capture_path: Path) -> dict:
    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    captured = json.loads(capture_path.read_text(encoding="utf-8"))
    known = {canonical_url(c["url"]) for c in gold["cases"]
             if c["kind"] == "official_capture" and c["expected_publish"]}
    raw = {canonical_url(r["url"]) for r in captured["results"]}
    accepted = {canonical_url(url) for url in captured["accepted_urls"]}
    return {"capture_date": captured.get("generated"), "gold_date": gold["as_of"],
            "known_eligible_urls": len(known), "search_found": len(known & raw),
            "prefilter_retained": len(known & accepted),
            "search_recall_on_gold_urls": len(known & raw) / len(known) if known else None,
            "search_errors": captured.get("search_errors", []), "missing_urls": sorted(known - raw)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, default=Path("benchmarks/gold.json"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--discovery-results", type=Path)
    args = parser.parse_args()
    result = evaluate(args.gold, load_yaml(Path("config/profile.yaml")))
    if args.discovery_results:
        result["discovery"] = evaluate_discovery(args.gold, args.discovery_results)
    text = json.dumps(result, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "results"}, indent=2))


if __name__ == "__main__":
    main()
