"""Published output contracts for overridable command capabilities.

When an external workflow backs a built-in capability (docs/command-overrides-increment-1.md), its
JSON response MUST satisfy the capability's contract before we use it — a bad shape never reaches the
apply path. Validation is dependency-free (no ``jsonschema``): the contracts are small and explicit,
and precise error messages matter more than schema machinery.

``describe()`` serves the contracts to external authors so they know exactly what to return.
"""

from __future__ import annotations

from typing import Any

# Bump when a contract's REQUIRED shape changes; sent to the external workflow in the payload so it
# can branch on the version it was authored against.
CONTRACT_VERSION = 1


class ContractError(ValueError):
    """The external workflow's output does not satisfy the capability contract."""


def _require_dict(capability: str, out: Any) -> dict:
    if not isinstance(out, dict):
        raise ContractError(f"{capability}: expected a JSON object, got {type(out).__name__}")
    return out


def _validate_refine(out: dict) -> dict:
    """refine → the revised spec markdown, optionally a change summary and new clarifying questions."""
    content = out.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ContractError("refine: 'content' is required and must be a non-empty string "
                            "(the revised Markdown spec)")
    result: dict = {"content": content}

    summary = out.get("summary")
    if summary is not None:
        if not isinstance(summary, str):
            raise ContractError("refine: 'summary', if present, must be a string")
        result["summary"] = summary

    questions = out.get("questions")
    if questions is not None:
        if not isinstance(questions, list):
            raise ContractError("refine: 'questions', if present, must be a list")
        norm: list[dict] = []
        for i, q in enumerate(questions):
            if not isinstance(q, dict) or not isinstance(q.get("prompt"), str) or not q["prompt"].strip():
                raise ContractError(f"refine: questions[{i}] must be an object with a non-empty "
                                    "string 'prompt'")
            norm.append({"prompt": q["prompt"]})
        result["questions"] = norm
    return result


def _validate_review(out: dict) -> dict:
    """review (/aireview) → advisory findings across reviewer lenses."""
    findings = out.get("findings")
    if not isinstance(findings, list):
        raise ContractError("review: 'findings' is required and must be a list (empty is allowed)")
    norm: list[dict] = []
    for i, f in enumerate(findings):
        if not isinstance(f, dict) or not isinstance(f.get("title"), str) or not f["title"].strip():
            raise ContractError(f"review: findings[{i}] must be an object with a non-empty 'title'")
        item = {
            "title": f["title"],
            "severity": "info" if f.get("severity") == "info" else "warning",
            "detail": f["detail"] if isinstance(f.get("detail"), str) else "",
        }
        if isinstance(f.get("lens"), str):
            item["lens"] = f["lens"]
        norm.append(item)
    return {"findings": norm}


def _validate_plan(out: dict) -> dict:
    """plan (/plan) → a proposed epic + INVEST user stories, plus optional clarifying questions."""
    epic = out.get("epic")
    if not isinstance(epic, dict) or not isinstance(epic.get("title"), str) or not epic["title"].strip():
        raise ContractError("plan: 'epic' must be an object with a non-empty 'title'")
    stories = out.get("stories")
    if not isinstance(stories, list):
        raise ContractError("plan: 'stories' is required and must be a list")
    norm_stories: list[dict] = []
    for i, s in enumerate(stories):
        if not isinstance(s, dict) or not isinstance(s.get("title"), str) or not s["title"].strip():
            raise ContractError(f"plan: stories[{i}] must be an object with a non-empty 'title'")
        norm_stories.append(s)  # pass through (title + any acceptance-criteria/summary fields)
    result: dict = {
        "enabled": True,
        "epic": {"title": epic["title"],
                 "summary": epic["summary"] if isinstance(epic.get("summary"), str) else ""},
        "stories": norm_stories,
    }
    q = out.get("clarifying_questions")
    if isinstance(q, list):
        result["clarifying_questions"] = q
    return result


def _validate_preview(out: dict) -> dict:
    """preview (/preview) → a single self-contained HTML document prototyping the spec (rendered in a
    sandboxed iframe in the Builder Preview pane)."""
    html = out.get("html")
    if not isinstance(html, str) or not html.strip():
        raise ContractError("preview: 'html' is required and must be a non-empty string "
                            "(a self-contained HTML document / React single-file prototype)")
    return {"html": html}


_VALIDATORS = {
    "refine": _validate_refine,
    "review": _validate_review,
    "plan": _validate_plan,
    "preview": _validate_preview,
}

# Human-readable schema served to external authors (kept in sync with the validators above).
_CONTRACTS: dict[str, dict] = {
    "refine": {
        "description": "Revise an existing product spec. Return the full revised Markdown, preserving "
                       "every stable identifier (G-N, NG-N, FR-N, NFR-N, AC-N) exactly.",
        "required": {"content": "string — the full revised Markdown spec"},
        "optional": {
            "summary": "string — a short description of what changed",
            "questions": "array of { prompt: string } — new clarifying questions to surface",
        },
    },
    "review": {
        "description": "Advisory AI review of a spec (requirements / security / architecture / "
                       "acceptance lenses). Return findings; an empty list is a valid, good answer.",
        "required": {"findings": "array of { title: string, severity: 'info'|'warning', "
                                 "detail: string, lens?: string }"},
        "optional": {},
    },
    "plan": {
        "description": "Decompose a spec into an epic + INVEST user stories (propose-only; a human "
                       "confirms before anything is created).",
        "required": {
            "epic": "object { title: string, summary?: string }",
            "stories": "array of { title: string, ...(summary / acceptance criteria) }",
        },
        "optional": {
            "clarifying_questions": "array of strings/objects — questions for the human to answer",
        },
    },
    "preview": {
        "description": "Prototype a spec as a runnable UI. Return a SINGLE self-contained artifact — a "
                       "complete HTML document, or a single-file React component (globals React/ReactDOM, "
                       "no imports) — with all CSS/JS inline and NO external/network resources. Rendered "
                       "in a sandboxed iframe in the Builder Preview pane.",
        "required": {"html": "string — the self-contained HTML document or React single-file prototype"},
        "optional": {},
    },
}


def supported() -> tuple[str, ...]:
    return tuple(_VALIDATORS.keys())


def validate(capability: str, out: Any) -> dict:
    """Validate + normalize the external workflow's output for ``capability``. Raises ContractError."""
    validator = _VALIDATORS.get(capability)
    if validator is None:
        raise ContractError(f"unknown capability '{capability}'")
    return validator(_require_dict(capability, out))


def describe() -> dict:
    """The full contract catalog (for GET .../commands/capabilities)."""
    return {"contract_version": CONTRACT_VERSION, "capabilities": _CONTRACTS}
