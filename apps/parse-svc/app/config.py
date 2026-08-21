"""parse-svc configuration (atlas #648). All from env — 12-factor. Mirrors graph-svc/config.py."""
from __future__ import annotations

import os


class Config:
    PORT = int(os.getenv("PORT", "8000"))
    # Service-to-service auth: Atlas sends this as X-Internal-Token. Empty → refuse all protected routes.
    INTERNAL_TOKEN = os.getenv("PARSE_SVC_TOKEN", "")
    # Max upload accepted (bytes) — a guard so a giant file can't OOM the worker. Default 25 MB.
    MAX_UPLOAD_BYTES = int(os.getenv("PARSE_MAX_UPLOAD_BYTES", str(25 * 1024 * 1024)))
    # Docling code/formula enrichment (atlas #651): detect code blocks in PDFs → fenced ```code (and
    # formulas → LaTeX). Adds the CodeFormula model (bigger image, slower parse). Default ON.
    CODE_ENRICHMENT = os.getenv("PARSE_CODE_ENRICHMENT", "1").lower() not in ("0", "false", "no", "")


config = Config()
