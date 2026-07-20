"""LLM gap-fill for run recipes (atlas #304, epic #302).

When the deterministic detector (``repo_scan.detect_recipe``) is low-confidence — ambiguous or
uncommon repos — an LLM reads the file tree + key config files and completes/corrects the recipe
(install / build / dev / port / runtimes / env / db). Its output is MERGED over the deterministic
base, which stays authoritative for high-signal fields. Best-effort: any failure keeps the base.

Uses the same shared boundary as the spec workflow: ``llm.call_llm`` + ``structured_output``.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..schemas.run_recipe import DatabaseSpec, EnvSpec, RunRecipe
from . import structured_output
from .llm import call_llm

logger = logging.getLogger(__name__)

SYSTEM = (
    "You are a build engineer. Given a repository's file list and key config files, determine exactly "
    "how to install, (optionally) build, and run its dev server for a live preview. The dev command "
    "MUST bind 0.0.0.0 and the given port. Output STRICT JSON only — no prose, no code fence."
)

_MAX_FILE = 4000
_KEY_BASENAMES = ("package.json", "pyproject.toml", "requirements.txt", "docker-compose.yml",
                  "docker-compose.yaml", "dockerfile", "makefile", "procfile", "readme.md")


def _context(files: dict[str, str], base: RunRecipe) -> str:
    tree = "\n".join(sorted(files.keys())[:200])
    key_blocks: list[str] = []
    for path, content in files.items():
        if content and path.split("/")[-1].lower() in _KEY_BASENAMES:
            key_blocks.append(f"--- {path} ---\n{content[:_MAX_FILE]}")
    keys = "\n\n".join(key_blocks)[:12000]
    return (
        f"File tree (truncated):\n{tree}\n\n"
        f"Key files:\n{keys}\n\n"
        f"A deterministic detector produced this (LOW confidence — improve/complete it):\n{base.model_dump()}\n\n"
        'Return JSON exactly of shape: {"project_type": str, "runtimes": [str], "subdir": str, '
        '"package_manager": str, "install": str, "build": str|null, "dev": str, "port": int, '
        '"env_required": [str], "database": {"needed": bool, "migrate": str|null}, "notes": [str]}.'
    )


def _merge(base: RunRecipe, data: dict) -> RunRecipe:
    def pick(field: str, base_val):
        v = data.get(field)
        return v if v not in (None, "", []) else base_val

    project_type = base.project_type if base.project_type != "other" else (data.get("project_type") or "other")
    db = data.get("database") or {}
    needed = bool(db.get("needed")) or base.database.needed
    database = DatabaseSpec(
        needed=needed,
        provider=base.database.provider or ("neon" if needed else None),
        migrate=db.get("migrate") or base.database.migrate,
    )
    notes = list(base.notes) + [n for n in (data.get("notes") or []) if isinstance(n, str)]
    notes.append("recipe refined by LLM (deterministic confidence was low)")
    port = data.get("port") if isinstance(data.get("port"), int) else base.port
    return RunRecipe(
        project_type=project_type,
        runtimes=pick("runtimes", base.runtimes),
        subdir=pick("subdir", base.subdir),
        package_manager=pick("package_manager", base.package_manager),
        install=pick("install", base.install),
        build=data.get("build") or base.build,
        dev=pick("dev", base.dev),
        port=port,
        env=EnvSpec(required=(data.get("env_required") or base.env.required)),
        database=database,
        confidence=max(base.confidence, 0.7),  # LLM-refined → usable, still shown for user confirm
        notes=notes,
    )


def refine(files: dict[str, str], base_recipe: RunRecipe, *, api_key: str,
           model: Optional[str] = None) -> RunRecipe:
    """Refine a low-confidence recipe with the LLM. Best-effort — returns the base on any failure."""
    try:
        raw = call_llm(SYSTEM, _context(files, base_recipe), model=model, api_key=api_key)
    except Exception:
        logger.exception("recipe_llm.refine: call_llm failed")
        return base_recipe
    data = structured_output.extract_json(raw or "")
    if not data:
        return base_recipe
    return _merge(base_recipe, data)
