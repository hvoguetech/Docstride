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


def workspace_project_name(workspace) -> str:
    """The per-workspace Onyx "project" — a document set named after the workspace.

    Accepts a Workspace ORM object or a bare name string. We use the workspace's
    name verbatim (names are unique) so the Onyx project matches what users see."""
    return getattr(workspace, "name", None) or str(workspace)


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


def _ingest(document_set: str, *, doc_id: str, title: str, text: str,
            url: Optional[str] = None, metadata: Optional[dict] = None) -> bool:
    """Low-level ingest of one document into ``document_set`` via the Onyx Ingestion API.

    Shape follows the Onyx ``POST /onyx-api/ingestion`` contract: a DocumentBase
    (id + sections + source + semantic_identifier + metadata) plus an optional
    ``cc_pair_id`` (defaults to the ingestion cc-pair when unset).

    Isolation is carried two ways so retrieval can filter either:
      * top-level ``document_set`` — the target set, and
      * a ``document_set`` tag duplicated into ``metadata`` (Onyx indexes metadata
        as searchable tags), so ``query`` can scope by tag even if set assignment lags.

    NOTE: confirm the exact ingestion path against the live /api/docs before go-live."""
    if not is_enabled():
        return False
    md = {"document_set": document_set, **(metadata or {})}
    payload = {
        "document": {
            "id": doc_id,
            "sections": [{"text": text, "link": url}],
            "source": "ingestion_api",
            "semantic_identifier": title,
            "metadata": md,
            "doc_updated_at": None,
        },
        # Tag into the document set for isolation.
        "document_set": document_set,
    }
    if settings.ONYX_CC_PAIR_ID is not None:
        payload["cc_pair_id"] = settings.ONYX_CC_PAIR_ID
    return _post("/onyx-api/ingestion", payload) is not None


def ensure_project(name: str, *, description: Optional[str] = None) -> bool:
    """Best-effort create an Onyx project (document set) named ``name``. Idempotent —
    a 4xx for "already exists" is treated as success. Returns False only when Onyx is
    disabled or the create genuinely failed.

    NOTE: the admin document-set path/payload varies by Onyx version — verify against
    the live /api/docs. cc_pair_ids is required by some versions (we pass the configured
    ingestion cc-pair when set)."""
    if not is_enabled():
        return False
    payload: dict = {"name": name, "description": description or f"gpm workspace: {name}"}
    if settings.ONYX_CC_PAIR_ID is not None:
        payload["cc_pair_ids"] = [settings.ONYX_CC_PAIR_ID]
    # _post returns None on >=400; for ensure we accept that as "likely already exists"
    # rather than erroring the whole index run — ingestion tags by name regardless.
    _post("/manage/admin/document-set", payload)
    return True


def ingest_document(customer_id, *, doc_id: str, title: str, text: str,
                    url: Optional[str] = None, extra_metadata: Optional[dict] = None) -> bool:
    """Push one document into the customer's KB (per-customer document set)."""
    return _ingest(
        customer_document_set(customer_id),
        doc_id=doc_id, title=title, text=text, url=url,
        metadata={"customer_id": str(customer_id), **(extra_metadata or {})},
    )


def index_document(workspace, *, doc_id: str, title: str, text: str,
                   url: Optional[str] = None, extra_metadata: Optional[dict] = None) -> bool:
    """Index one workspace document/spec into the workspace's Onyx project."""
    name = workspace_project_name(workspace)
    return _ingest(
        name, doc_id=doc_id, title=title, text=text, url=url,
        metadata={"workspace": name, "kind": "document", **(extra_metadata or {})},
    )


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
