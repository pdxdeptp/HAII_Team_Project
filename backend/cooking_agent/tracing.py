"""
Optional LangSmith tracing for LangGraph + LangChain runtimes.

Enable with environment variables (see ``backend/.env`` or docs). No-op when tracing is off.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)


def init_langsmith_tracing() -> None:
    """
    Normalize env and log status. Actual trace export is handled by LangChain/LangGraph
    when ``LANGCHAIN_TRACING_V2=true`` and an API key is set.
    """
    raw = os.environ.get("LANGCHAIN_TRACING_V2", "").strip().lower()
    if raw not in ("true", "1", "yes", "on"):
        return

    key = (
        os.environ.get("LANGCHAIN_API_KEY", "").strip()
        or os.environ.get("LANGSMITH_API_KEY", "").strip()
    )
    if not key:
        logger.warning(
            "LANGCHAIN_TRACING_V2 is enabled but LANGCHAIN_API_KEY / "
            "LANGSMITH_API_KEY is missing; LangSmith will not receive runs."
        )
        return

    os.environ.setdefault("LANGCHAIN_API_KEY", key)
    os.environ.setdefault("LANGCHAIN_PROJECT", "cooking-assistant")
    logger.info(
        "LangSmith tracing enabled (LANGCHAIN_PROJECT=%s)",
        os.environ.get("LANGCHAIN_PROJECT"),
    )
