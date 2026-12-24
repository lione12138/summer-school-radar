"""Offline, field-level retrieval benchmark. Labels never enter ranking or extraction."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
from typing import Sequence

from bs4 import BeautifulSoup

from .ai_cache import AICache
from .ai_pipeline import _load_semantic_config, _semantic_ranker
from .evidence_snippets import build_evidence_snippets
from .models import Page, Source
from .semantic import SemanticChunk
from .utils import clean_space


def load_cases(path: Path) -> tuple[list[Page], dict[str, dict[str, str]]]:
    pages, labels = [], {}
    for item in json.loads(path.read_text(encoding="utf-8"))["cases"]:
        html = (path.parent / item["page"]).read_text(encoding="utf-8")
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        title = clean_space(soup.title.get_text(" ")) if soup.title else item["title"]
        text = clean_space(soup.get_text(" "))
        url = "https://capture.example.edu/" + item["id"]
        if url in labels or not item["fields"] or any(not quote or text.count(quote) != 1
                                                      for quote in item["fields"].values()):
            raise ValueError(f"Duplicate case or non-unique reference evidence: {item['id']}")
        source = Source(item["id"], url, "1", "global", "capture")
        pages.append(Page(url, title, text, html, source, date(2026, 12, 24)))
        labels[url] = item["fields"]
    return pages, labels


def measure(chunks: Sequence[SemanticChunk], labels: dict[str, dict[str, str]], limit: int) -> dict:
    groups = defaultdict(list)
    for chunk in chunks:
        if chunk.page_url in labels:
            groups[chunk.page_url].append(chunk)
    totals, selected, kept = Counter(), Counter(), Counter()
    missing = []
    for url, fields in labels.items():
        blocks = groups[url][:limit]
        snippets = build_evidence_snippets(blocks)
        for field, quote in fields.items():
            totals[field] += 1
            selected[field] += int(any(quote in chunk.text for chunk in blocks))
            if any(s["page_url"] == url and quote in s["text"] for s in snippets):
                kept[field] += 1
            else:
                missing.append([url.rsplit("/", 1)[-1], field])
    total, hits = sum(totals.values()), sum(kept.values())
    return {
        "pages": len(labels), "references": total, "in_selected_blocks": sum(selected.values()),
        "in_snippets": hits, "recall": round(hits / total, 4) if total else None,
        "by_field": {key: {"total": totals[key], "kept": kept[key]} for key in sorted(totals)},
        "missing": missing,
    }


def rerank(chunks: Sequence[SemanticChunk], model, query: str) -> list[SemanticChunk]:
    """Experimental second pass over a small pool per page, never part of production."""
    if not chunks:
        return []
    scores = model.predict([(query, c.text) for c in chunks], show_progress_bar=False)
    return [chunk for _, chunk in sorted(zip(scores, chunks), key=lambda pair: -float(pair[0]))]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("benchmarks/evidence-fields.json"))
    parser.add_argument("--config", type=Path, default=Path("config/ai.yaml"))
    parser.add_argument("--cross-encoder", type=Path, help="Optional local model directory")
    parser.add_argument("--cache", type=Path, default=Path("logs/evidence-benchmark"))
    args = parser.parse_args()
    from sentence_transformers import SentenceTransformer
    pages, labels = load_cases(args.cases)
    config = _load_semantic_config(args.config)
    limit = int(config["top_k_chunks_per_page"])
    pool = 2 * limit if args.cross_encoder else limit
    ranker = _semantic_ranker(dict(config, top_k_chunks_per_page=pool))
    ranker._model = SentenceTransformer(config["embedding_model"], local_files_only=True)
    ranker.vector_cache = AICache(True, args.cache)
    chunks = ranker.rank_pages(pages)
    result = {"hybrid": measure(chunks, labels, limit)}
    if args.cross_encoder:
        from sentence_transformers import CrossEncoder
        model = CrossEncoder(str(args.cross_encoder.resolve(strict=True)), local_files_only=True, max_length=512)
        result["reranked"] = measure(rerank(chunks, model, config["query"]), labels, limit)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
