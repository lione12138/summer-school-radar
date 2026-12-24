"""Content-addressed document and query vectors, separate from page selection."""
from __future__ import annotations

import base64
from typing import Any, Sequence

from .utils import content_hash


def encode_texts(model: Any, model_name: str, texts: Sequence[str], cache=None):
    """Encode each distinct input once. Never share scores, page URLs or decisions."""
    import numpy as np

    unique = list(dict.fromkeys(texts))
    use_cache = cache is not None and cache.enabled
    dimension_fn = getattr(model, "get_embedding_dimension", None) or getattr(model, "get_sentence_embedding_dimension", None)
    dimension = dimension_fn() if dimension_fn else None
    keys = {}
    vectors = {}
    if use_cache:
        for text in unique:
            key = keys[text] = content_hash(f"float32-v1\0{model_name}\0{text}")
            raw = cache.get("vectors", key)
            if not isinstance(raw, str):
                continue
            try:
                vector = np.frombuffer(base64.b64decode(raw, validate=True), dtype="<f4")
            except (ValueError, TypeError):
                continue
            if (vector.size and (dimension is None or vector.size == dimension)
                    and np.isfinite(vector).all()):
                vectors[text] = vector
    missing = [text for text in unique if text not in vectors]
    if missing:
        encoded = np.asarray(model.encode(missing, batch_size=8, convert_to_numpy=True), dtype="<f4")
        if encoded.ndim == 1:
            encoded = encoded.reshape(1, -1)
        if (encoded.ndim != 2 or len(encoded) != len(missing) or not encoded.shape[1]
                or not np.isfinite(encoded).all()):
            raise ValueError("Invalid semantic encoder output")
        for text, vector in zip(missing, encoded):
            vectors[text] = vector
            if use_cache:
                cache.set("vectors", keys[text], base64.b64encode(vector.tobytes()).decode("ascii"))
    return np.asarray([vectors[text] for text in texts], dtype=float)
