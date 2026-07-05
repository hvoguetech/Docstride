"""Tool definitions + sandboxed execution for the coding agent.

Mirrors the Claude Code toolset (read / write / edit files, list, grep, bash) but
*every* path is resolved inside a single workspace root and validated to stay there,
so the model can't read or clobber anything outside the directory the agent was
pointed at. ``run_bash`` runs with the workspace as CWD and a hard timeout.

The schemas returned by :func:`tool_schemas` are Anthropic ``input_schema`` blocks
(``{"name", "description", "input_schema"}``) — fed straight into
``messages.create(tools=...)``. Write/bash tools are omitted from the schema *and*
rejected at dispatch when their permission flag is off, so a read-only agent can
never mutate the tree even if the model hallucinates a tool name.
"""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

# Guardrails so a single tool result can't blow the context window / eat memory.
_MAX_OUTPUT_CHARS = 30_000      # per tool result (read_file, bash, grep …)
_MAX_READ_BYTES = 2_000_000     # refuse to slurp files larger than this
_MAX_GREP_MATCHES = 200
_MAX_LIST_ENTRIES = 500


class ToolError(Exception):
    """Recoverable, model-facing error — surfaced back as an ``is_error`` tool result
    so the agent can adjust, rather than crashing the loop."""


@dataclass
class ToolResult:
    output: str
    is_error: bool = False


def _truncate(text: str, limit: int = _MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    omitted = len(text) - limit
    return text[:limit] + f"\n\n… [truncated {omitted} chars]"


class ToolBox:
    """Executes tool calls against a sandboxed workspace ``root``."""

    def __init__(
        self,
        root: str | os.PathLike,
        *,
        allow_write: bool = True,
        allow_bash: bool = True,
        bash_timeout: int = 120,
    ) -> None:
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise ToolError(f"workspace root is not a directory: {self.root}")
        self.allow_write = allow_write
        self.allow_bash = allow_bash
        self.bash_timeout = bash_timeout
        self._handlers: Dict[str, Callable[[dict], str]] = {
            "read_file": self._read_file,
            "list_dir": self._list_dir,
            "grep": self._grep,
            "write_file": self._write_file,
            "edit_file": self._edit_file,
            "run_bash": self._run_bash,
        }

    # ---- path safety ----------------------------------------------------
    def _resolve(self, raw: str) -> Path:
        """Resolve ``raw`` (relative to root, or absolute) and refuse anything that
        escapes the workspace root via ``..`` or symlink."""
        if not raw or not str(raw).strip():
            raise ToolError("path is required")
        p = Path(raw)
        p = (p if p.is_absolute() else self.root / p).resolve()
        try:
            p.relative_to(self.root)
        except ValueError:
            raise ToolError(f"path escapes the workspace root: {raw}")
        return p

    def _rel(self, p: Path) -> str:
        return os.path.relpath(p, self.root)

    # ---- dispatch -------------------------------------------------------
    def execute(self, name: str, args: dict) -> ToolResult:
        handler = self._handlers.get(name)
        if handler is None:
            return ToolResult(f"unknown tool: {name}", is_error=True)
        if name in ("write_file", "edit_file") and not self.allow_write:
            return ToolResult("write is disabled for this agent (read-only)", is_error=True)
        if name == "run_bash" and not self.allow_bash:
            return ToolResult("run_bash is disabled for this agent", is_error=True)
        try:
            return ToolResult(handler(args or {}))
        except ToolError as e:
            return ToolResult(str(e), is_error=True)
        except Exception as e:  # never let a tool bug kill the loop
            return ToolResult(f"tool error: {type(e).__name__}: {e}", is_error=True)

    # ---- read-only tools ------------------------------------------------
    def _read_file(self, args: dict) -> str:
        path = self._resolve(args.get("path", ""))
        if not path.exists():
            raise ToolError(f"no such file: {self._rel(path)}")
        if path.is_dir():
            raise ToolError(f"is a directory (use list_dir): {self._rel(path)}")
        if path.stat().st_size > _MAX_READ_BYTES:
            raise ToolError(f"file too large to read ({path.stat().st_size} bytes)")
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            raise ToolError(f"cannot read {self._rel(path)}: {e}")
        lines = text.splitlines()
        offset = int(args.get("offset") or 0)
        limit = args.get("limit")
        if offset or limit is not None:
            end = offset + int(limit) if limit is not None else len(lines)
            lines = lines[offset:end]
        else:
            offset = 0
        # cat -n style; line numbers are display-only (note said so in the prompt).
        numbered = "\n".join(f"{i + offset + 1:>6}\t{ln}" for i, ln in enumerate(lines))
        return _truncate(numbered) if numbered else "(empty file)"

    def _list_dir(self, args: dict) -> str:
        path = self._resolve(args.get("path", "."))
        if not path.exists():
            raise ToolError(f"no such directory: {self._rel(path)}")
        if not path.is_dir():
            raise ToolError(f"not a directory: {self._rel(path)}")
        entries = []
        for name in sorted(os.listdir(path)):
            full = path / name
            entries.append(name + ("/" if full.is_dir() else ""))
            if len(entries) >= _MAX_LIST_ENTRIES:
                entries.append(f"… (listing capped at {_MAX_LIST_ENTRIES})")
                break
        header = f"{self._rel(path)}/" if path != self.root else "./"
        return header + "\n" + "\n".join(entries) if entries else header + "\n(empty)"

    def _grep(self, args: dict) -> str:
        pattern = args.get("pattern")
        if not pattern:
            raise ToolError("pattern is required")
        flags = re.IGNORECASE if args.get("ignore_case") else 0
        try:
            rx = re.compile(pattern, flags)
        except re.error as e:
            raise ToolError(f"bad regex: {e}")
        base = self._resolve(args.get("path", "."))
        glob = args.get("glob")
        matches: List[str] = []
        walk_root = base if base.is_dir() else base.parent
        for dirpath, dirnames, filenames in os.walk(walk_root):
            # prune noise dirs in place
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            for fn in filenames:
                if glob and not fnmatch.fnmatch(fn, glob):
                    continue
                fp = Path(dirpath) / fn
                if not base.is_dir() and fp != base:
                    continue
                try:
                    if fp.stat().st_size > _MAX_READ_BYTES:
                        continue
                    with fp.open("r", encoding="utf-8", errors="ignore") as fh:
                        for lineno, line in enumerate(fh, 1):
                            if rx.search(line):
                                matches.append(f"{self._rel(fp)}:{lineno}:{line.rstrip()[:300]}")
                                if len(matches) >= _MAX_GREP_MATCHES:
                                    matches.append(f"… (capped at {_MAX_GREP_MATCHES} matches)")
                                    return _truncate("\n".join(matches))
                except OSError:
                    continue
        return _truncate("\n".join(matches)) if matches else "no matches"

    # ---- mutating tools -------------------------------------------------
    def _write_file(self, args: dict) -> str:
        path = self._resolve(args.get("path", ""))
        content = args.get("content")
        if content is None:
            raise ToolError("content is required")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"wrote {len(content)} chars to {self._rel(path)}"

    def _edit_file(self, args: dict) -> str:
        path = self._resolve(args.get("path", ""))
        old = args.get("old_string")
        new = args.get("new_string")
        if old is None or new is None:
            raise ToolError("old_string and new_string are required")
        if not path.is_file():
            raise ToolError(f"no such file: {self._rel(path)}")
        text = path.read_text(encoding="utf-8", errors="replace")
        count = text.count(old)
        if count == 0:
            raise ToolError("old_string not found in file (must match exactly, incl. whitespace)")
        replace_all = bool(args.get("replace_all"))
        if count > 1 and not replace_all:
            raise ToolError(f"old_string is ambiguous ({count} matches); add more context or set replace_all")
        path.write_text(text.replace(old, new), encoding="utf-8")
        where = f"{count} occurrences" if replace_all else "1 occurrence"
        return f"edited {self._rel(path)} ({where})"

    def _run_bash(self, args: dict) -> str:
        command = args.get("command")
        if not command or not str(command).strip():
            raise ToolError("command is required")
        timeout = min(int(args.get("timeout") or self.bash_timeout), self.bash_timeout)
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=str(self.root),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            raise ToolError(f"command timed out after {timeout}s")
        out = proc.stdout or ""
        err = proc.stderr or ""
        parts = []
        if out:
            parts.append(out)
        if err:
            parts.append(("" if not out else "\n") + "[stderr]\n" + err)
        if proc.returncode != 0:
            parts.append(f"\n[exit code {proc.returncode}]")
        return _truncate("".join(parts).strip() or f"(no output; exit {proc.returncode})")


_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache",
              ".pytest_cache", "dist", "build", ".next", ".turbo"}


# ---- Anthropic tool schemas --------------------------------------------
_READ_TOOLS = [
    {
        "name": "read_file",
        "description": "Read a UTF-8 text file in the workspace. Returns cat -n style numbered "
                       "lines (numbers are display-only — do not include them in edits). "
                       "Optional offset/limit select a line range.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "path relative to the workspace root"},
                "offset": {"type": "integer", "description": "0-based first line to return"},
                "limit": {"type": "integer", "description": "max lines to return"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "list_dir",
        "description": "List the entries of a directory (dirs shown with a trailing slash).",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "dir relative to root; defaults to '.'"}},
        },
    },
    {
        "name": "grep",
        "description": "Search file contents by Python regex. Returns path:line:text matches. "
                       "Optional glob (e.g. '*.py') filters filenames; skips VCS/build dirs.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Python regular expression"},
                "path": {"type": "string", "description": "dir/file to search; defaults to '.'"},
                "glob": {"type": "string", "description": "filename glob filter, e.g. '*.ts'"},
                "ignore_case": {"type": "boolean"},
            },
            "required": ["pattern"],
        },
    },
]

_WRITE_TOOLS = [
    {
        "name": "write_file",
        "description": "Create or overwrite a file with the given content (parent dirs created).",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "Replace an exact substring in a file. old_string must match exactly "
                       "(including whitespace) and be unique unless replace_all is true.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_string": {"type": "string"},
                "new_string": {"type": "string"},
                "replace_all": {"type": "boolean"},
            },
            "required": ["path", "old_string", "new_string"],
        },
    },
]

_BASH_TOOL = {
    "name": "run_bash",
    "description": "Run a shell command with the workspace as the working directory. "
                   "Returns combined stdout/stderr and the exit code. Use for tests, builds, git.",
    "input_schema": {
        "type": "object",
        "properties": {
            "command": {"type": "string"},
            "timeout": {"type": "integer", "description": "seconds (capped by the agent config)"},
        },
        "required": ["command"],
    },
}


def tool_schemas(allow_write: bool = True, allow_bash: bool = True) -> List[dict]:
    """Anthropic tool schemas for the enabled capabilities."""
    tools = list(_READ_TOOLS)
    if allow_write:
        tools += _WRITE_TOOLS
    if allow_bash:
        tools.append(_BASH_TOOL)
    return tools
