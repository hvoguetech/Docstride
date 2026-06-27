"""KnowledgeHub via Onyx Cloud (RAG search/answer) — FR-4.

Two operations: ingest customer KB/resolved-ticket content, and query it (deflection
at intake + agent answer suggestions). Per-customer isolation is enforced by a
**document set per customer**; every query is filtered to that set (+ the org set),
so customer A's queries can never retrieve customer B's content.

Gated on ONYX_API_KEY (no-ops without it). The HTTP specifics live in the small
``_post`` helper + the two endpoint functions, isolated so the exact Onyx paths
(confirmed: POST /chat/send-chat-message; ingestion path: verify against /api/docs)
are trivial to adjust. Tests monkeypatch ``_post``.
"""

from __future__ import annotations

import logging
from typing import Optional

import httpx

from ..core.config import settings

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    return bool(settings.ONYX_ENABLED and settings.ONYX_API_KEY)


def customer_document_set(customer_id) -> str:
    """The per-customer isolation boundary (one Onyx document set per customer)."""
    return f"cust-{customer_id}"


def _post(path: str, payload: dict) -> Optional[dict]:
    """POST to the Onyx API with the configured key. Returns JSON or None on failure."""
    if not is_enabled():
        return None
    url = f"{settings.ONYX_API_URL.rstrip('/')}{path}"
    try:
        resp = httpx.post(
            url, json=payload,
            headers={"Authorization": f"Bearer {settings.ONYX_API_KEY}",
                     "Content-Type": "application/json"},
            timeout=20.0,
        )
        if resp.status_code >= 400:
            logger.warning("onyx %s → %s: %s", path, resp.status_code, resp.text[:300])
            return None
        return resp.json() if resp.content else {}
    except httpx.HTTPError:
        logger.exception("onyx request to %s failed", path)
        return None


def ingest_document(customer_id, *, doc_id: str, title: str, text: str,
                    url: Optional[str] = None, extra_metadata: Optional[dict] = None) -> bool:
    """Push one document into the customer's KB (Onyx Ingestion API).

    NOTE: verify the ingestion path/payload against the live /api/docs before
    activation — the shape below follows the documented Danswer/Onyx DocumentBase
    (id + sections + source + semantic_identifier + metadata)."""
    if not is_enabled():
        return False
    metadata = {"customer_id": str(customer_id), **(extra_metadata or {})}
    payload = {
        "document": {
            "id": doc_id,
            "sections": [{"text": text, "link": url}],
            "source": "ingestion_api",
            "semantic_identifier": title,
            "metadata": metadata,
        },
        # Tag into the per-customer document set for isolation.
        "document_set": customer_document_set(customer_id),
    }
    return _post("/onyx-api/ingestion", payload) is not None


def query(customer_id, question: str) -> Optional[dict]:
    """Ask the customer's KB (+ org set) and return {answer, citations}.

    Retrieval is filtered to this customer's document set + the org set — the
    isolation boundary. Returns None when disabled/failed (caller degrades)."""
    if not is_enabled():
        return None
    payload = {
        "message": question,
        "include_citations": True,
        "chat_session_info": {"persona_id": 0},  # built-in Search Agent
        "search_filters": {
            "document_set": [customer_document_set(customer_id), settings.ONYX_ORG_DOCUMENT_SET],
        },
        "stream": False,
    }
    data = _post("/chat/send-chat-message", payload)
    if data is None:
        return None
    return {"answer": data.get("answer"), "citations": data.get("citation_info") or []}
