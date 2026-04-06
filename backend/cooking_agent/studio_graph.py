"""
LangGraph Studio / ``langgraph dev`` entrypoint.

Exposes a module-level ``graph`` (compiled ``StateGraph``) required by ``langgraph.json``.
This is the same topology as production ``get_compiled_cooking_graph()`` but compiled
in-process for Studio so the CLI can import it without going through the FastAPI singleton.
"""

from __future__ import annotations

from cooking_agent.graph import build_cooking_graph

graph = build_cooking_graph()

__all__ = ["graph"]
