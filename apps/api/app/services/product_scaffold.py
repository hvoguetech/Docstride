"""Product scaffold (atlas #663) — on product create, seed a standard folder + docs skeleton under the
product's Documents folder so a new product starts with an organized, agent-ready knowledge base.

Mirrors ``product-agent-skeleton``: agent instructions (CLAUDE.md / AGENTS.md), a README, a /docs tree
(product · features · design · architecture · engineering), plus empty homes for .claude/skills and the
code apps (backend/frontend/mobile). Idempotent (resolve-or-create folders; skip a doc that already
exists in its folder) and best-effort (a hiccup must never fail product creation).
"""

import hashlib
import logging
import uuid
from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import Folder, Document, DocumentRevision
from ..models.product import Product
from ..models.user import User
from ..models.workspace import Workspace

logger = logging.getLogger(__name__)

# Bump when the seed templates below change — a new version + changed content lets a re-run refresh
# UNTOUCHED generated docs to the latest template (edited ones are always preserved). Content-hash is
# the real refresh trigger; the version is recorded for provenance/debugging.
SCAFFOLD_VERSION = "1"


def _hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


# Folders under the product root, PARENTS FIRST (so each parent exists before its child is created).
_DIRS = [
    "docs", "docs/product", "docs/features", "docs/design", "docs/architecture", "docs/engineering",
    ".claude", ".claude/skills", "backend", "frontend", "mobile",
]

# Seed documents: path (relative to the product root) → markdown body. From product-agent-skeleton.
_FILES: dict[str, str] = {
    "CLAUDE.md": """# Claude Code Instructions

Read and follow `AGENTS.md`.

Use relevant documentation under `/docs` before making substantial changes.

Claude-specific reusable workflows may be added under `.claude/skills/`.
""",
    "AGENTS.md": """# Agent Instructions

Before making changes:

1. Understand the requested task.
2. Identify the affected feature.
3. Read relevant documentation under `/docs/features`.
4. Read applicable shared documentation under `/docs/design`, `/docs/architecture`, and `/docs/engineering`.
5. Inspect the existing implementation before introducing new patterns.
6. Prefer existing conventions, components, and abstractions.
7. Run relevant tests after changes.
8. Update documentation when behavior or important decisions change.

## Documentation model

- `/docs/product` = product-wide context
- `/docs/features` = vertical feature-specific knowledge
- `/docs/design` = shared UX and visual decisions
- `/docs/architecture` = shared technical architecture
- `/docs/engineering` = coding and testing standards
""",
    "README.md": """# Product Repository

Shared product repository for backend, frontend, and mobile applications.

See `AGENTS.md` for coding-agent instructions and `docs/` for project knowledge.
""",
    "docs/product/overview.md": """# Product Overview

## Purpose
TODO

## Users
TODO

## Core Problems
TODO

## Core Capabilities
TODO

## Important Terminology
TODO
""",
    "docs/features/README.md": """# Features

Create a folder here only when a feature needs dedicated documentation.

Start small:

```text
feature-name/
└── README.md
```

Split into `backend.md`, `frontend.md`, `mobile.md`, `decisions.md`, or other files only when complexity requires it.
""",
    "docs/design/principles.md": """# Design Principles

TODO: Add shared UX and visual principles as they become established.
""",
    "docs/design/decisions.md": """# Design Decisions

Record important shared design decisions.

## Decision: <Title>

### Context
TODO

### Decision
TODO

### Reason
TODO

### Date
TODO
""",
    "docs/architecture/overview.md": """# Architecture Overview

## System Overview
TODO

## Backend
TODO

## Frontend
TODO

## Mobile
TODO

## Data
TODO

## External Services
TODO

## Deployment
TODO
""",
    "docs/architecture/decisions.md": """# Architecture Decisions

## Decision: <Title>

### Status
Accepted

### Context
TODO

### Decision
TODO

### Alternatives Considered
TODO

### Consequences
TODO

### Date
TODO
""",
    "docs/engineering/standards.md": """# Engineering Standards

- Follow existing patterns before introducing new abstractions.
- Prefer simple implementations.
- Handle errors explicitly.
- Do not expose secrets.
- Keep dependencies intentional.

Add backend, frontend, or mobile-specific rules as needed.
""",
    "docs/engineering/testing.md": """# Testing

Changes should include testing proportional to their risk.

- Unit tests for isolated logic.
- Integration tests for databases, APIs, queues, and service boundaries.
- UI tests for important interaction behavior.
- End-to-end tests for critical user journeys.
- Add regression tests for bug fixes when practical.
""",
}


def _ensure_child_folder(db: Session, ws: Workspace, parent: Folder, name: str) -> Folder:
    """Resolve-or-create a child folder under ``parent`` (LTREE path = parent.path + unique label)."""
    from ..api.folders import folder_ltree_label
    from ..rbac import fga
    existing = (db.query(Folder)
                .filter(Folder.workspace_id == ws.id, Folder.parent_id == parent.id,
                        Folder.name == name).first())
    if existing is not None:
        return existing
    fid = uuid.uuid4()
    label = folder_ltree_label(name, fid)
    path = f"{parent.path}.{label}" if parent.path else label
    folder = Folder(id=fid, workspace_id=ws.id, repository_id=None, parent_id=parent.id,
                    name=name, path=path)
    db.add(folder); db.flush()
    try:
        fga.set_folder_workspace(folder.id, ws.slug, parent_id=parent.id)
    except Exception:
        logger.warning("FGA folder registration failed for %s", folder.id, exc_info=True)
    return folder


def _current_text(db: Session, doc: Document) -> str:
    if not doc.current_revision_id:
        return ""
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    return (rev.content_text if rev else "") or ""


def _write_revision(db: Session, doc: Document, title: str, text: str, author: User, summary: str) -> None:
    """Append a new revision with ``text`` and point the doc at it (used for both seed + safe refresh).
    Uses the same revision shape the parser publishes: markdown in content_text + content_json."""
    last = (db.query(DocumentRevision.revision_number)
            .filter(DocumentRevision.document_id == doc.id)
            .order_by(DocumentRevision.revision_number.desc()).first())
    n = (last[0] if last else 0) + 1
    rev = DocumentRevision(document_id=doc.id, revision_number=n, editor_id=author.id, title=title,
                           content_json={"type": "doc", "format": "markdown", "source": text},
                           content_html="", content_text=text, summary=summary)
    db.add(rev); db.flush()
    doc.current_revision_id = rev.id


def _ensure_doc(db: Session, ws: Workspace, product: Product, folder_id, title: str,
                text: str, author: User, scaffold_key: str) -> None:
    """Seed a generated markdown Document in ``folder_id`` (homed on the product), OR non-destructively
    refresh it on a re-run. Provenance: scaffold_key marks it generated, scaffold_hash records the
    content the scaffold last wrote. Refresh rules (never lose user work):
      • no doc yet                          → create it (marked generated)
      • generated + UNTOUCHED + template changed → new revision with the new template (safe refresh)
      • generated + user-EDITED (hash differs)   → skip silently (preserve their version)
      • not generated (user-authored, or a pre-provenance doc) → skip (never touch)
    """
    from ..rbac import fga
    h = _hash(text)
    existing = (db.query(Document)
                .filter(Document.workspace_id == ws.id, Document.folder_id == folder_id,
                        Document.title == title).first())
    if existing is not None:
        if not existing.scaffold_key:
            return  # user-authored (or seeded before provenance existed) — leave it alone
        if _hash(_current_text(db, existing)) != existing.scaffold_hash:
            return  # user has edited this generated doc — preserve silently
        if existing.scaffold_hash != h:   # template content changed → safe refresh
            _write_revision(db, existing, title, text, author, "Product scaffold (updated)")
        existing.scaffold_key = scaffold_key
        existing.scaffold_version = SCAFFOLD_VERSION
        existing.scaffold_hash = h
        return
    doc = Document(title=title, workspace_id=ws.id, repository_id=None, product_id=product.id,
                   author_id=author.id, folder_id=folder_id,
                   scaffold_key=scaffold_key, scaffold_version=SCAFFOLD_VERSION, scaffold_hash=h)
    db.add(doc); db.flush()
    _write_revision(db, doc, title, text, author, "Product scaffold")
    try:
        fga.set_document_placement(doc.id, author.username, folder_id=folder_id)
        fga.set_document_workspace(doc.id, ws.slug)
    except Exception:
        logger.warning("FGA document registration failed for %s", doc.id, exc_info=True)


def scaffold_product(db: Session, ws: Workspace, product: Product, root: Folder,
                     author: User) -> Optional[dict]:
    """Seed the standard folder + docs skeleton under ``root`` (the product's Documents folder).
    Best-effort — returns {folders, docs} counts, or None if it failed entirely."""
    try:
        # Everything lives under a single hidden ".product" folder (dot-prefixed → hidden in the
        # Documents UI unless "show hidden" is on) so the scaffold doesn't clutter the product's docs.
        base = _ensure_child_folder(db, ws, root, ".product")
        folders: dict[str, Folder] = {"": base}
        for path in _DIRS:
            parent_path, _, name = path.rpartition("/")
            folders[path] = _ensure_child_folder(db, ws, folders[parent_path], name)
        for filepath, content in _FILES.items():
            dirpath, _, filename = filepath.rpartition("/")
            _ensure_doc(db, ws, product, folders[dirpath].id, filename, content, author,
                        scaffold_key=filepath)
        return {"folders": len(_DIRS), "docs": len(_FILES)}
    except Exception:
        logger.warning("product scaffold failed for %s", product.id, exc_info=True)
        return None
