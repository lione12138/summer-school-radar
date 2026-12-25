from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Sequence

from .run_date import current_date
from .models import Candidate, Page
from .atomic_io import write_text_atomic
from .evidence_signals import detect_signals, strong_signals
from .hybrid_retrieval import select_blocks
from .programme_scope import PROGRAMME_RE as _TYPE_OPPORTUNITY_HINT_RE
from .retrieval_language import dated_training_call, has_programme_signal
from .retrieval_vectors import encode_texts
from .semantic_sections import section_chunks
from .utils import clean_space


class SemanticDependencyError(RuntimeError):
    """Raised when optional semantic dependencies are not installed."""


@dataclass(slots=True)
class SemanticChunk:
    page_url: str
    page_title: str
    source_name: str
    chunk_index: int
    text: str
    score: float


def chunk_text(text: str, chunk_size_chars: int, chunk_overlap_chars: int) -> list[str]:
    cleaned = clean_space(text)
    if not cleaned:
        return []
    if chunk_size_chars <= 0:
        raise ValueError("chunk_size_chars must be positive")
    if chunk_overlap_chars < 0:
        raise ValueError("chunk_overlap_chars must be non-negative")
    if chunk_overlap_chars >= chunk_size_chars:
        raise ValueError("chunk_overlap_chars must be smaller than chunk_size_chars")
    if len(cleaned) <= chunk_size_chars:
        return [cleaned]

    chunks: list[str] = []
    step = chunk_size_chars - chunk_overlap_chars
    start = 0
    while start < len(cleaned):
        chunk = cleaned[start : start + chunk_size_chars].strip()
        if chunk:
            chunks.append(chunk)
        if start + chunk_size_chars >= len(cleaned):
            break
        start += step
    return chunks


_CORE_OPPORTUNITY_HINT_RE = re.compile(
    r"\b(application deadline|deadline|apply|applications? (?:are|is|open|closed|close|accepted|"
    r"deadline|portal|form)|registration|register|fee|fees|cost|tuition|funding|funded|"
    r"scholarship|grant|bursary|eligibility|eligible|participants?|important dates|programme dates)\b",
    flags=re.IGNORECASE,
)
_BOILERPLATE_HINTS = (
    "skip to main content",
    "privacy policy",
    "data protection",
    "cookie",
    "cookies",
    "newsletter",
    "subscribe",
    "follow us",
    "external links",
    "contact us",
    "members area",
    "login",
    "menu home",
    "home about",
    "site map",
)
_LOW_VALUE_PAGE_RE = re.compile(
    r"\b(login|membership|admissions?|academic calendar|scholarships? - an overview|"
    r"all events|events archive|previous editions|newsletter|privacy|site map|"
    r"training overview|browse our list of trainings|course catalogue)\b",
    flags=re.IGNORECASE,
)
_LOW_VALUE_TITLE_RE = re.compile(
    r"\b(archive|previous editions?|all events|funding database|contact|login|"
    r"scholarships? - an overview|no summer schools scheduled)\b",
    flags=re.IGNORECASE,
)
_LOW_VALUE_URL_RE = re.compile(
    r"(?:/archive|archive-|previous-editions|funding-database|/contact/?$)",
    flags=re.IGNORECASE,
)


def useful_semantic_chunk(
    text: str,
    page_title: str = "",
    page_url: str = "",
    *,
    require_programme_signal: bool = True,
) -> bool:
    cleaned = clean_space(text)
    if not cleaned:
        return False
    combined = clean_space(f"{page_title} {cleaned}")
    lowered = cleaned.lower()
    if _LOW_VALUE_TITLE_RE.search(page_title) or _LOW_VALUE_URL_RE.search(page_url):
        return False
    if require_programme_signal and not has_programme_signal(combined):
        return False
    if strong_signals(cleaned):
        return True
    core_hits = len(_CORE_OPPORTUNITY_HINT_RE.findall(cleaned))
    boilerplate_hits = sum(1 for hint in _BOILERPLATE_HINTS if hint in lowered)
    low_value = bool(_LOW_VALUE_PAGE_RE.search(combined))
    if "skip to main content" in lowered and core_hits == 0:
        return False
    if boilerplate_hits >= 1 and core_hits == 0:
        return False
    if boilerplate_hits >= 3 and core_hits < 2:
        return False
    if low_value and core_hits < 2:
        return False
    # A real programme can describe benefits without repeating a heading
    # or an English keyword in every paragraph. The encoder ranks that prose.
    return bool(core_hits or detect_signals(cleaned) or len(cleaned) >= 64)


def semantic_text_preview(text: str, limit: int = 500) -> str:
    cleaned = clean_space(text)
    if len(cleaned) <= limit:
        return cleaned
    match = _CORE_OPPORTUNITY_HINT_RE.search(cleaned) or _TYPE_OPPORTUNITY_HINT_RE.search(cleaned)
    if not match:
        return cleaned[:limit]
    context_before = min(120, max(0, limit // 3))
    start = max(0, match.start() - context_before)
    end = min(len(cleaned), start + limit)
    preview = cleaned[start:end].strip()
    if start > 0:
        preview = "..." + preview
    return preview[:limit]


class SemanticRanker:
    def __init__(
        self,
        *,
        embedding_model: str,
        query: str,
        chunk_size_chars: int,
        chunk_overlap_chars: int,
        top_k_chunks_per_page: int,
        min_similarity_score: float,
        require_programme_signal: bool = True,
        model: Any | None = None,
        field_queries: dict[str, str] | None = None,
        vector_cache=None,
    ) -> None:
        self.embedding_model = embedding_model
        self.query = query
        self.chunk_size_chars = chunk_size_chars
        self.chunk_overlap_chars = chunk_overlap_chars
        self.top_k_chunks_per_page = top_k_chunks_per_page
        self.min_similarity_score = min_similarity_score
        self.require_programme_signal = require_programme_signal
        self._model = model
        self.queries = {"general": query, **(field_queries or {})}
        self.vector_cache = vector_cache

    def rank_pages(self, pages: Sequence[Page], max_pages: int | None = None) -> list[SemanticChunk]:
        selected_pages = list(pages[:max_pages] if max_pages is not None else pages)
        if not selected_pages:
            return []

        prepared = []
        for page in selected_pages:
            if (self.require_programme_signal and not has_programme_signal(f"{page.title} {page.text}")
                    and not dated_training_call(page.title, page.text)):
                continue
            chunks = list(dict.fromkeys(
                text for text in section_chunks(page, self.chunk_size_chars, self.chunk_overlap_chars)
                if useful_semantic_chunk(text, page.title, page.url, require_programme_signal=False)
            ))
            if chunks:
                prepared.append((page, chunks))
        if not prepared:
            return []
        query_vectors = self._embed(list(self.queries.values()))
        ranked: list[SemanticChunk] = []
        # Pool small pages for inference only. Slice back by owner before
        # computing lexical statistics, relevance or coverage.
        for offset in range(0, len(prepared), 16):
            batch = prepared[offset:offset + 16]
            vectors = self._embed([text for _, blocks in batch for text in blocks])
            pos = 0
            for page, chunks in batch:
                page_vectors = vectors[pos:pos + len(chunks)]
                pos += len(chunks)
                similarities = {name: self._cosine_scores(query_vectors[i], page_vectors)
                                for i, name in enumerate(self.queries)}
                for index, score in select_blocks(chunks, self.queries, similarities,
                                                  self.min_similarity_score, self.top_k_chunks_per_page):
                    ranked.append(SemanticChunk(page.url, page.title, page.source.name, index, chunks[index], score))
        return ranked

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - exercised through CLI failure path.
            raise SemanticDependencyError(
                "semantic ranking requires optional dependencies; install with "
                'pip install -e ".[dev,semantic]"'
            ) from exc
        self._model = SentenceTransformer(self.embedding_model)
        return self._model

    def _embed(self, texts: Sequence[str]) -> Any:
        try:
            return encode_texts(self._get_model(), self.embedding_model, texts, self.vector_cache)
        except ImportError as exc:  # pragma: no cover - exercised through CLI failure path.
            raise SemanticDependencyError(
                "semantic ranking requires optional dependencies; install with "
                'pip install -e ".[dev,semantic]"'
            ) from exc

    @staticmethod
    def _cosine_scores(query_embedding: Any, chunk_embeddings: Any) -> Any:
        import numpy as np

        query_norm = np.linalg.norm(query_embedding)
        chunk_norms = np.linalg.norm(chunk_embeddings, axis=1)
        denominator = chunk_norms * query_norm
        denominator = np.where(denominator == 0, 1.0, denominator)
        return (chunk_embeddings @ query_embedding) / denominator


def unique_pages(pages: Iterable[Page]) -> list[Page]:
    seen: set[str] = set()
    unique: list[Page] = []
    for page in pages:
        if page.url in seen:
            continue
        seen.add(page.url)
        unique.append(page)
    return unique


def semantic_page_matches_candidate(page_url: str, candidates: Sequence[Candidate]) -> bool:
    return any(
        page_url == candidate.source_url or bool(candidate.application_link and page_url == candidate.application_link)
        for candidate in candidates
    )


def write_semantic_sidecars(
    chunks: Sequence[SemanticChunk],
    *,
    candidates: Sequence[Candidate],
    site_dir: Path,
    reports_dir: Path,
    embedding_model: str,
    query: str,
    metadata: dict[str, Any] | None = None,
    warnings: Sequence[str] | None = None,
) -> tuple[Path, Path]:
    payload = build_semantic_payload(
        chunks,
        candidates=candidates,
        embedding_model=embedding_model,
        query=query,
        metadata=metadata,
        warnings=warnings,
    )
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    site_path = site_dir / "semantic_chunks.json"
    report_path = reports_dir / f"{payload['generated']}.semantic.json"
    write_text_atomic(site_path, text)
    write_text_atomic(report_path, text)
    return site_path, report_path


def build_semantic_payload(
    chunks: Sequence[SemanticChunk],
    *,
    candidates: Sequence[Candidate],
    embedding_model: str,
    query: str,
    metadata: dict[str, Any] | None = None,
    warnings: Sequence[str] | None = None,
) -> dict[str, Any]:
    return {
        "generated": current_date(date.today).isoformat(),
        "embedding_model": embedding_model,
        "query": query,
        "metadata": metadata or {},
        "warnings": list(warnings or []),
        "items": [
            {
                "page_url": chunk.page_url,
                "page_title": chunk.page_title,
                "source_name": chunk.source_name,
                "chunk_index": chunk.chunk_index,
                "score": round(chunk.score, 6),
                "text_preview": semantic_text_preview(chunk.text, limit=500),
                "matched_existing_candidate": semantic_page_matches_candidate(chunk.page_url, candidates),
            }
            for chunk in chunks
        ],
    }
