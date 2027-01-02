"""Replay short 2027 call excerpts offline. The scores are diagnostic only.

Detection counts any answer on a positive excerpt. Matched answers must
also contain the specified English tokens. Neither score verifies a complete
translation or measures retrieval from entire pages.
"""

from collections import Counter
import json
from pathlib import Path
import re

from research_school_radar.decision_costs import cost_note
from research_school_radar.decision_places import places_note
from research_school_radar.decision_selection import history_note, selection_note


SAMPLE = Path(__file__).resolve().parents[1] / "benchmarks" / "decision_notes.json"
PARSERS = {
    "places": places_note,
    "selection": selection_note,
    "cost": cost_note,
    "history": lambda text: history_note(text, 2027),
}


def _tokens(text: str) -> set[str]:
    # Keep 10, 100, 10% and 2010 distinct while accepting 1,000 and 1000.
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text.casefold())
    text = re.sub(r"(?<=\d)\s+%", "%", text)
    return set(re.findall(r"\d+(?:\.\d+)?%?|[^\W\d_]+(?:-[^\W\d_]+)*", text))


def _scores(counts: Counter) -> dict:
    matched = counts["matched"]
    detected = matched + counts["partial"]
    predicted = detected + counts["false_positives"]
    positives = detected + counts["omissions"]
    return {
        "samples": counts.total(),
        "matched": matched,
        "partial": counts["partial"],
        "false_positives": counts["false_positives"],
        "omissions": counts["omissions"],
        "true_negatives": counts["true_negatives"],
        "detected": detected,
        "detection_precision": detected / predicted if predicted else None,
        "detection_recall": detected / positives if positives else None,
        "precision": matched / predicted if predicted else None,
        "recall": matched / positives if positives else None,
    }


def evaluate(cases: list[dict], parsers=PARSERS) -> dict:
    groups = {kind: Counter() for kind in parsers}
    review = []
    for row in cases:
        kind = row["kind"]
        answer = parsers[kind](row["text"])
        missing = []
        if not row["match"]:
            outcome = "false_positives" if answer else "true_negatives"
        elif not answer:
            outcome = "omissions"
        else:
            tokens = _tokens(answer[0])
            missing = [key for key in row["expect"] if key.casefold() not in tokens]
            outcome = "partial" if missing else "matched"
        groups[kind][outcome] += 1
        if outcome not in {"matched", "true_negatives"}:
            review.append(dict(num=row["num"], kind=kind, outcome=outcome, missing=missing))
    return {
        "by_kind": {kind: _scores(counts) for kind, counts in groups.items()},
        "total": _scores(sum(groups.values(), Counter())),
        "review": review,
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(json.loads(SAMPLE.read_text(encoding="utf-8"))), indent=2))
