"""graph-svc configuration (atlas #626, epic #625). All from env — 12-factor."""
from __future__ import annotations

import os


class Config:
    PORT = int(os.getenv("PORT", "8000"))
    # FalkorDB (per-tenant named graph = namespace)
    FALKORDB_HOST = os.getenv("FALKORDB_HOST", "localhost")
    FALKORDB_PORT = int(os.getenv("FALKORDB_PORT", "6379"))
    # Service-to-service auth: Atlas sends this as X-Internal-Token. Empty → refuse all protected routes.
    INTERNAL_TOKEN = os.getenv("GRAPH_SVC_TOKEN", "")
    # LLM extraction (OpenAI-compatible; point OPENAI_BASE_URL at the LiteLLM proxy for spend tracking).
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
    OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL") or None
    OPENAI_EXTRACT_MODEL = os.getenv("OPENAI_EXTRACT_MODEL", "gpt-4o-mini")


config = Config()
