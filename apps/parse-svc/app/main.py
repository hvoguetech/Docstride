"""parse-svc — Atlas-owned document-parsing service (atlas #648).

High-fidelity PDF/Word → markdown via Docling, isolated in its own service so the heavy parsing deps stay
out of api/graph-svc. Protected routes require the X-Internal-Token header (service-to-service); Atlas is
the only caller, and it FALLS BACK to its in-process pypdf/python-docx parser if this service is
unavailable — so parse-svc is a fidelity upgrade, never a hard dependency.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile

from .config import config
from . import parse

app = FastAPI(title="atlas-parse-svc", version="0.1.0")


def require_token(x_internal_token: Optional[str] = Header(None)) -> None:
    if not config.INTERNAL_TOKEN:
        raise HTTPException(status_code=503, detail="parse-svc not configured (PARSE_SVC_TOKEN unset)")
    if x_internal_token != config.INTERNAL_TOKEN:
        raise HTTPException(status_code=401, detail="invalid or missing X-Internal-Token")


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "service": "atlas-parse-svc"}


@app.post("/parse", dependencies=[Depends(require_token)])
async def parse_document(file: UploadFile = File(...)) -> Dict[str, Any]:
    """Parse one uploaded document into markdown. Returns {title, markdown, chars}. 415 for unsupported
    types / no extractable text (so the caller can fall back), 413 when the upload exceeds the cap."""
    content = await file.read()
    if len(content) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="file too large")
    try:
        title, markdown = parse.to_markdown(file.filename or "upload", content)
    except parse.ParseError as e:
        raise HTTPException(status_code=415, detail=str(e))
    return {"title": title, "markdown": markdown, "chars": len(markdown)}
