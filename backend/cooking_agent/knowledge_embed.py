"""
Optional **embedding retrieval** for kitchen snippets (Gemini ``embed_content``).

No Milvus/Qdrant: vectors stay in process memory. Enable with
``COOKING_KNOWLEDGE_EMBED=1`` (still requires ``COOKING_KNOWLEDGE_RAG=1`` for
``tool_hints`` to call retrieval). Falls back silently if API fails.
"""

from __future__ import annotations

import logging
import math
import os
import threading
from typing import Any

from google import genai
from google.genai import types

logger = logging.getLogger(__name__)

DEFAULT_EMBED_MODEL = "gemini-embedding-001"

_lock = threading.Lock()
_index: list[dict[str, Any]] | None = None
_index_failed: bool = False


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


def knowledge_embed_enabled() -> bool:
    return _env_bool("COOKING_KNOWLEDGE_EMBED", False)


def _embed_model() -> str:
    return os.environ.get("COOKING_KNOWLEDGE_EMBED_MODEL", DEFAULT_EMBED_MODEL).strip()


def chunk_embed_text(chunk: dict[str, Any]) -> str:
    kws = " ".join(chunk.get("keywords") or [])
    body = str(chunk.get("body") or "")
    return f"{kws}\n{body}".strip()


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def reset_embedding_index() -> None:
    """Clear in-memory vectors (e.g. after credential fix or JSON change)."""
    global _index, _index_failed
    with _lock:
        _index = None
        _index_failed = False


def clear_embedding_index_for_tests() -> None:
    reset_embedding_index()


def _ensure_index_unlocked(chunks: list[dict[str, Any]]) -> bool:
    global _index, _index_failed
    if _index is not None:
        return True
    if _index_failed:
        return False
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key or not chunks:
        _index_failed = True
        return False
    texts = [chunk_embed_text(c) for c in chunks]
    try:
        client = genai.Client(api_key=api_key)
        resp = client.models.embed_content(
            model=_embed_model(),
            contents=texts,
            config=types.EmbedContentConfig(task_type="RETRIEVAL_DOCUMENT"),
        )
        embs = resp.embeddings or []
        if len(embs) != len(chunks):
            logger.warning(
                "Embedding count mismatch: %s vs %s chunks",
                len(embs),
                len(chunks),
            )
            _index_failed = True
            return False
        built: list[dict[str, Any]] = []
        for c, e in zip(chunks, embs, strict=True):
            vals = list(e.values or [])
            if not vals:
                continue
            built.append(
                {
                    "id": c["id"],
                    "body": c["body"],
                    "vector": vals,
                }
            )
        _index = built
        logger.info(
            "Kitchen knowledge embedding index ready: %d vectors (%s)",
            len(built),
            _embed_model(),
        )
        return True
    except Exception:
        logger.exception("Kitchen embedding index build failed")
        _index_failed = True
        return False


def ensure_embedding_index(chunks: list[dict[str, Any]]) -> bool:
    with _lock:
        return _ensure_index_unlocked(chunks)


def query_embedding_scores(user_text: str, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Return ``{id, body, score, score_emb}`` sorted by cosine desc (``score`` mirrors ``score_emb``).
    Empty if disabled, no key, or index/query embed fails.
    """
    text = (user_text or "").strip()
    if not text or not knowledge_embed_enabled():
        return []
    with _lock:
        if not _ensure_index_unlocked(chunks):
            return []
        rows = list(_index or [])
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        return []
    try:
        client = genai.Client(api_key=api_key)
        qresp = client.models.embed_content(
            model=_embed_model(),
            contents=text,
            config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY"),
        )
        qe = (qresp.embeddings or [None])[0]
        qv = list(qe.values or []) if qe else []
        if not qv:
            return []
    except Exception:
        logger.exception("Kitchen query embedding failed")
        return []

    scored: list[dict[str, Any]] = []
    for row in rows:
        vec = row.get("vector") or []
        sim = cosine_similarity(qv, vec)
        if sim > 0:
            scored.append(
                {
                    "id": row["id"],
                    "body": row["body"],
                    "score": sim,
                    "score_emb": sim,
                }
            )
    scored.sort(key=lambda x: (-float(x["score"]), str(x["id"])))
    return scored
