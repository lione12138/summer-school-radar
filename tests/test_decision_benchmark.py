"""Lock in known positive and negative excerpts and test the offline scoring contract."""

from datetime import date
import json
from pathlib import Path
from runpy import run_path
from urllib.parse import urlsplit


runner = run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "benchmark_decision_notes.py"))
evaluate = runner["evaluate"]


def test_independent_excerpts_have_provenance_and_both_classes():
    cases = json.loads(runner["SAMPLE"].read_text(encoding="utf-8"))
    assert len({row["num"] for row in cases}) == len({row["url"] for row in cases}) == len(cases) == 30
    assert {(row["kind"], row["match"]) for row in cases} == {
        (kind, flag) for kind in ("places", "selection", "cost", "history") for flag in (False, True)
    }
    for row in cases:
        url = urlsplit(row["url"])
        assert url.scheme == "https" and url.hostname and not url.username and not url.password
        assert date.fromisoformat(row["captured"]).year in {2026, 2027}
        assert 1 <= len(row["text"].split()) <= 25
        assert isinstance(row["match"], bool)
        assert isinstance(row["expect"], list) and (row["match"] or not row["expect"])
        assert all(token.casefold() in runner["_tokens"](token) for token in row["expect"])
    result = evaluate(cases)
    assert result["total"]["samples"] == sum(group["samples"] for group in result["by_kind"].values()) == 30
    assert not result["review"], result["review"]
    assert result["total"]["matched"] == 18 and result["total"]["true_negatives"] == 12


def test_decision_scores_count_partial_answers_once_and_pool_examples():
    cases = [
        dict(num=1, kind="places", match=True, text="10 places", expect=["10"]),
        dict(num=2, kind="places", match=True, text="100 places", expect=["10"]),
        dict(num=3, kind="places", match=True, text="", expect=["10"]),
        dict(num=4, kind="places", match=False, text="groups of 10", expect=[]),
        dict(num=5, kind="history", match=False, text="", expect=[]),
        dict(num=6, kind="history", match=True, text="Around 30 % of 1,000 applications", expect=["30%", "1000"]),
    ]

    def parse(text):
        return (text, "示例") if text else None

    result = evaluate(cases, {"places": parse, "history": parse})
    total = result["total"]
    assert total["matched"] == 2 and total["detected"] == 3
    assert total["partial"] == total["omissions"] == total["false_positives"] == total["true_negatives"] == 1
    assert total["precision"] == total["recall"] == 0.5
    assert total["detection_precision"] == total["detection_recall"] == 0.75
    assert result["by_kind"]["places"]["precision"] == 1 / 3
    assert result["by_kind"]["history"]["recall"] == 1
    assert [row["num"] for row in result["review"]] == [2, 3, 4]
    assert result["review"][0]["missing"] == ["10"]


def test_zero_denominators_do_not_imply_perfect_scores():
    row = dict(num=1, kind="cost", match=False, text="Deposit form", expect=[])
    result = evaluate([row], {"cost": lambda text: None})
    assert result["total"]["precision"] is None and result["total"]["recall"] is None
