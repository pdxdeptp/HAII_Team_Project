"""
Lightweight kitchen knowledge retrieval (RAG v0: **keyword overlap**, no embeddings).

Load JSON snippets from disk; used by ``tool_hints`` when ``COOKING_KNOWLEDGE_RAG=1``.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_cache: list[dict[str, Any]] | None = None
_cache_path: str | None = None


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


def knowledge_rag_enabled() -> bool:
    return _env_bool("COOKING_KNOWLEDGE_RAG", False)


def _default_json_path() -> Path:
    raw = os.environ.get("COOKING_KNOWLEDGE_PATH", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return (
        Path(__file__).resolve().parent.parent / "data" / "knowledge" / "kitchen_snippets.json"
    )


def load_kitchen_chunks(*, force: bool = False) -> list[dict[str, Any]]:
    """Public read-only chunk list (for embedding index builders)."""
    return _load_chunks(force=force)


def _load_chunks(*, force: bool = False) -> list[dict[str, Any]]:
    global _cache, _cache_path
    path = _default_json_path()
    key = str(path)
    with _lock:
        if not force and _cache is not None and _cache_path == key:
            return list(_cache)
        if not path.is_file():
            logger.warning("Kitchen knowledge file missing: %s", path)
            _cache = []
            _cache_path = key
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            chunks = data.get("chunks") if isinstance(data, dict) else None
            if not isinstance(chunks, list):
                chunks = []
            norm: list[dict[str, Any]] = []
            for c in chunks:
                if not isinstance(c, dict):
                    continue
                kws = c.get("keywords")
                if not isinstance(kws, list):
                    continue
                body = str(c.get("body") or "").strip()
                if not body:
                    continue
                kw_list = [str(x).strip() for x in kws if str(x).strip()]
                if not kw_list:
                    continue
                norm.append(
                    {
                        "id": str(c.get("id") or "")[:64],
                        "keywords": kw_list,
                        "body": body,
                    }
                )
            _cache = norm
            _cache_path = key
            logger.debug("Loaded %d kitchen knowledge chunks from %s", len(norm), path)
            return list(norm)
        except Exception:
            logger.exception("Failed to load kitchen knowledge %s", path)
            _cache = []
            _cache_path = key
            return []


def clear_knowledge_cache_for_tests() -> None:
    global _cache, _cache_path
    with _lock:
        _cache = None
        _cache_path = None


def search_kitchen_knowledge(user_text: str, *, top_k: int = 2) -> list[dict[str, Any]]:
    """
    Score chunks by keyword hits in ``user_text``; optionally merge Gemini
    embedding similarity when ``COOKING_KNOWLEDGE_EMBED=1``.

    Each hit: ``{id, body, score}``; hybrid rows may include ``score_kw``,
    ``score_emb`` for debugging.
    """
    text = (user_text or "").strip()
    if not text:
        return []
    chunks = _load_chunks()
    k = max(1, top_k)

    scored_kw: list[tuple[int, dict[str, Any]]] = []
    for c in chunks:
        kw_score = sum(1 for kw in c["keywords"] if kw in text)
        if kw_score > 0:
            scored_kw.append(
                (
                    kw_score,
                    {
                        "id": c["id"],
                        "body": c["body"],
                        "score": kw_score,
                    },
                )
            )
    scored_kw.sort(key=lambda x: (-x[0], x[1]["id"]))
    kw_hits = [dict(x[1]) for x in scored_kw[:k]]

    from cooking_agent import knowledge_embed as kem

    if not kem.knowledge_embed_enabled():
        return kw_hits

    if not kem.ensure_embedding_index(chunks):
        return kw_hits

    emb_ranked = kem.query_embedding_scores(text, chunks)
    emb_top = emb_ranked[: max(k * 2, k)]

    if not kw_hits:
        return [
            {
                "id": x["id"],
                "body": x["body"],
                "score": round(float(x["score_emb"]), 4),
                "score_emb": float(x["score_emb"]),
            }
            for x in emb_top[:k]
        ]

    by_id: dict[str, dict[str, Any]] = {}
    for h in kw_hits:
        by_id[str(h["id"])] = {
            "id": h["id"],
            "body": h["body"],
            "score_kw": float(h["score"]),
            "score_emb": 0.0,
        }
    for h in emb_top:
        i = str(h["id"])
        if i in by_id:
            by_id[i]["score_emb"] = float(h["score_emb"])
        else:
            by_id[i] = {
                "id": h["id"],
                "body": h["body"],
                "score_kw": 0.0,
                "score_emb": float(h["score_emb"]),
            }
    merged: list[dict[str, Any]] = []
    for row in by_id.values():
        combined = row["score_kw"] * 2.5 + row["score_emb"]
        merged.append(
            {
                "id": row["id"],
                "body": row["body"],
                "score": combined,
                "score_kw": row["score_kw"],
                "score_emb": row["score_emb"],
            }
        )
    merged.sort(key=lambda x: (-float(x["score"]), str(x["id"])))
    out = merged[:k]
    for o in out:
        o["score"] = round(float(o["score"]), 4)
    return out


def best_substitute_hint_from_knowledge(user_text: str) -> str | None:
    """Single merged hint line for substitute-style questions, or None."""
    if not knowledge_rag_enabled():
        return None
    hits = search_kitchen_knowledge(user_text, top_k=2)
    if not hits:
        return None
    if len(hits) == 1:
        return hits[0]["body"]
    return hits[0]["body"] + "；" + hits[1]["body"]
