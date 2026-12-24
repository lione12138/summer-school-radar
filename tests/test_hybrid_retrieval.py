"""Offline regression tests. Production embeddings are optional in CI."""
from datetime import date
from pathlib import Path
from dataclasses import replace

import pytest

from research_school_radar.ai_cache import AICache, semantic_cache_key
from research_school_radar.ai_pipeline import _load_semantic_config, _rank_semantic_pages, _semantic_ranker
from research_school_radar.models import Page, Source
from research_school_radar.semantic import SemanticChunk, useful_semantic_chunk


def page(*, slug="river", text="Applications open. Course fee: EUR 150.", title="River Summer School 2027"):
    url = f"https://training.example.edu/{slug}"
    source = Source("Institute", url, "1", "global", "course")
    return Page(url, title, text, f"<main>{text}</main>", source, date(2026, 12, 24))


def config():
    return _load_semantic_config(Path("config/ai.yaml"))


@pytest.mark.parametrize(("title", "text"), [
    ("River Summer School", "Financial support is available to selected applicants."),
    ("River Summer School", "Course dates: 2–8 July 2027."),
    ("River Summer School", "申请截止日期为2027年1月15日。"),
    ("暑期学校", "注册费：免费。"),
    ("École d’été", "Date limite de candidature : 2 avril 2027."),
])
def test_evidence_can_reach_encoder(title, text):
    assert useful_semantic_chunk(text, title)


def test_anonymous_page_cannot_borrow_a_project_from_the_field_query():
    assert not useful_semantic_chunk("Fee: EUR 100.", "University of Physics")
    assert not useful_semantic_chunk("Cookie settings. Subscribe to our newsletter.", "Summer School")


def test_bm25_and_fusion_respect_distinctive_terms_and_skip_empty_hits():
    from research_school_radar.hybrid_retrieval import bm25, reciprocal_rank_fusion
    lexical = bm25(["course overview"] * 3 + ["Travel grants and fellowships."], "travel grants")
    assert lexical[-1] > 0 and lexical[:-1] == [0, 0, 0]
    assert bm25(["fees", "fees"], "support") == [0, 0]
    fused = reciprocal_rank_fusion([0.91, 0.89, 0.45], [0, 1.3, 0])
    assert fused[1] > fused[0] > fused[2]
    assert fused == reciprocal_rank_fusion([91, 89, 45], [0, 0.3, 0])


def test_budget_goes_to_complementary_fields(monkeypatch):
    from research_school_radar import semantic
    cfg = config()
    assert cfg["top_k_chunks_per_page"] == 3
    assert len(cfg["field_queries"]) == 8
    blocks = [
        "River Summer School. Apply now. Application deadline: 2 April 2027.",
        "Applications open. River Summer School. Apply now. Application deadline: 2 April 2027.",
        "The participation fee is EUR 170. No travel grants are available.",
        "Course dates: 2–8 July 2027. Only doctoral students may apply.",
    ]
    monkeypatch.setattr(semantic, "section_chunks", lambda *args: blocks)
    ranker = _semantic_ranker(cfg)
    calls = []

    def embed(texts):
        calls.append(texts)
        return list(texts)

    def similarity(query, chunks):
        if query == cfg["query"]:
            return [0.96, 0.95, 0.41, 0.36]
        return [0.59, 0.58, 0.61, 0.63]

    monkeypatch.setattr(ranker, "_embed", embed)
    monkeypatch.setattr(ranker, "_cosine_scores", similarity)
    ranked = ranker.rank_pages([page()])
    assert len(calls) == 2 and len(calls[0]) == 9 and calls[1] == blocks
    assert len(ranked) == 3
    assert {blocks[2], blocks[3]} <= {x.text for x in ranked}
    assert all(0.30 <= x.score <= 1 for x in ranked)


def test_same_plain_text_different_structure_or_query_invalidates_ranking():
    cfg = config()
    original = semantic_cache_key(page(), cfg)
    assert original != semantic_cache_key(replace(page(), html="<p>Different markup</p>"), cfg)
    assert original != semantic_cache_key(page(), dict(cfg, field_queries={"fee": "new price"}))


def test_vector_reuse_is_per_model_and_literal_not_position(tmp_path):
    np = pytest.importorskip("numpy")
    from research_school_radar.retrieval_vectors import encode_texts

    class Model:
        calls = []

        def get_sentence_embedding_dimension(self):
            return 2

        def encode(self, texts, **kwargs):
            self.calls.append(texts)
            return [[len(s), 1] for s in texts]
    model = Model()
    cache = AICache(True, tmp_path)
    a = encode_texts(model, "a", ["abc", "x", "x"], cache)
    b = encode_texts(model, "a", ["x", "abc", "y"], cache)
    assert np.array_equal(a[0], b[1])
    assert model.calls == [["abc", "x"], ["y"]]
    encode_texts(model, "b", ["abc"], cache)
    assert len(model.calls) == 3
    for path in (tmp_path / "vectors").glob("*.json"):
        path.write_text('"broken cache"', encoding="utf8")
    encode_texts(model, "b", ["abc"], cache)
    assert len(model.calls) == 4


def test_page_rejections_do_not_spend_global_cap_even_on_cache_hits(monkeypatch, tmp_path):
    from research_school_radar import ai_pipeline
    cfg = dict(config(), max_pages_for_ai=1)
    bad = page(slug="old", title="River Summer School 2015", text="Application deadline: 1 January 2015.")
    good = page(text="Applications open. Application deadline: 10 January 2099.")
    cache = AICache(True, tmp_path)
    calls = []

    def rank(self, pages):
        calls.append(list(pages))
        return [SemanticChunk(p.url, p.title, p.source.name, 0, p.text, 0.98 if p == bad else 0.56) for p in pages]

    monkeypatch.setattr(ai_pipeline.SemanticRanker, "rank_pages", rank)
    for _ in range(2):
        metrics = {}
        chunks = _rank_semantic_pages(cfg, [bad, good], cache, candidates=[], metrics=metrics)
        assert [c.page_url for c in chunks] == [good.url]
        assert metrics["early_rejections"].get("past_explicit_year") == 1
    assert calls == [[good]]


def test_final_grouping_retains_field_order_after_ranking():
    from research_school_radar.llm_extract import _chunks_by_page
    chunks = [SemanticChunk("a", "", "", 1, "fee", 0.45), SemanticChunk("b", "", "", 0, "x", 0.85),
              SemanticChunk("a", "", "", 0, "overview", 0.9)]
    assert _chunks_by_page(chunks, max_pages=1, max_chunks=2) == [[chunks[0], chunks[2]]]


def test_negative_and_tiered_evidence_is_kept_with_its_conditions():
    from research_school_radar.evidence_snippets import build_evidence_snippets, strong_signals
    terms = "Registration fee for students: EUR 150. Registration fee for others: EUR 550."
    assert build_evidence_snippets([{"text": terms}])[0]["text"] == terms
    assert "funding" in strong_signals("Travel, accommodation and personal expenses are not included.")
    assert "date" in strong_signals("The course takes place 31 January to 6 February 2027.")


def test_shared_embeddings_never_share_owners(monkeypatch):
    ranker = _semantic_ranker(config())
    first = page(slug="first")
    second = page(slug="second")
    calls = []

    def embed(values):
        calls.append(values)
        return values

    monkeypatch.setattr(ranker, "_embed", embed)
    monkeypatch.setattr(ranker, "_cosine_scores", lambda query, values: [0.75] * len(values))
    ranked = ranker.rank_pages([first, second])
    assert len(calls) == 2
    assert [c.page_url for c in ranked] == [first.url, second.url]


def test_grant_limit_beats_another_application_form_on_a_tie():
    from research_school_radar.hybrid_retrieval import select_blocks
    texts = ["Travel grants are available. Applications are open.",
             "Limited financial support is available. Scholarships cover travel."]
    order = select_blocks(texts, {"general": "school"}, {"general": [0.6, 0.6]}, 0.3, 1)
    assert order == [(1, 0.6)]
