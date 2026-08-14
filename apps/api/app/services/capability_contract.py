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


_VALIDATORS = {
    "refine": _validate_refine,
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
