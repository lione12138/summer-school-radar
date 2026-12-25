"""Model-free CI checks. Dense and cross-encoder measurements run separately."""
from pathlib import Path

import pytest

from research_school_radar.ai_pipeline import _load_semantic_config, _semantic_ranker
from research_school_radar.evidence_benchmark import load_cases, measure, rerank
from research_school_radar.evidence_snippets import build_evidence_snippets
from research_school_radar.semantic import SemanticChunk


def test_capture_labels_are_literal_and_the_splits_do_not_share_documents():
    development, dev = load_cases(Path("benchmarks/evidence-fields.json"))
    holdout, check = load_cases(Path("benchmarks/evidence-holdout.json"))
    access, restrictions = load_cases(Path("benchmarks/access-holdout.json"))
    assert len(dev) == 17 and sum(map(len, dev.values())) == 58
    assert len(check) == 12 and sum(map(len, check.values())) == 41
    assert len(restrictions) == 8 and sum(map(len, restrictions.values())) == 17
    assert set(restrictions).isdisjoint(dev.keys() | check.keys())
    assert {p.text for p in access}.isdisjoint(p.text for p in development + holdout)
    assert set(dev).isdisjoint(check)
    assert {p.text for p in development}.isdisjoint(p.text for p in holdout)


@pytest.mark.parametrize("suite", ["evidence-fields", "evidence-holdout", "access-holdout"])
def test_neutral_dense_ranks_preserve_field_coverage_on_development_captures(monkeypatch, suite):
    pages, labels = load_cases(Path("benchmarks") / f"{suite}.json")
    cfg = _load_semantic_config(Path("config/ai.yaml"))
    ranker = _semantic_ranker(cfg)
    monkeypatch.setattr(ranker, "_embed", lambda texts: list(texts))
    monkeypatch.setattr(ranker, "_cosine_scores", lambda q, texts: [0.6] * len(texts))
    blocks = ranker.rank_pages(pages)
    result = measure(blocks, labels, cfg["top_k_chunks_per_page"])
    # The calendar is a discovery input. Its individual event dates must
    # be checked on detail pages. Neutral vectors also miss one date.
    gaps = {("official-069", "date"), ("coverage-ictp-list", "date"), ("coverage-ictp-list", "deadline")}
    assert set(map(tuple, result["missing"])) <= (gaps if suite == "access-holdout" else set())
    for page in pages:
        group = [chunk for chunk in blocks if chunk.page_url == page.url]
        assert len(group) <= 3
        snippets = build_evidence_snippets(group)
        assert len(snippets) <= 20
        assert all(s["text"] in page.text and len(s["text"]) <= 450 for s in snippets)


def test_reranking_is_bounded_by_page_and_other_pages_cannot_supply_a_quote():
    class Model:
        def predict(self, pairs, **kwargs):
            return [0.25, 0.5, 0.9]

    first = SemanticChunk("a", "", "", 0, "Registration fee: EUR 30.", 0.85)
    second = SemanticChunk("a", "", "", 1, "Application deadline: 1 May 2027.", 0.7)
    foreign = SemanticChunk("b", "", "", 0, "Registration fee: EUR 30.", 0.6)
    ranked = rerank([first, second, foreign], Model(), "application")
    result = measure(ranked, {"a": {"fee": first.text, "deadline": second.text}}, 1)
    assert result["in_selected_blocks"] == result["in_snippets"] == 1
    assert result["missing"] == [["a", "fee"]]
