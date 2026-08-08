"""Runtime NL->SQL over the structured project graph (atlas #263 follow-up).

The whole approach: instead of a fixed menu of query tools, the LLM writes a query at runtime against
a documented, read-only, tenant-scoped view schema (``kb.*``, see migration 0101) — so it can answer
open-ended relational/aggregate questions ("which user made which comment, how many, who resolved
them, what activity followed") that RAG over chunked text can't. This is the platform's edge over raw
Claude Code: exact SQL over a typed graph, not grep over files.

Safety is layered because the SQL is model-authored:
  * validate_sql — parses with sqlglot; rejects anything that isn't ONE read-only SELECT, or that
    references a relation outside the ``kb`` schema; injects a LIMIT.
  * run — executes on an isolated connection with ``SET ROLE kb_readonly`` (best-effort), the tenant
    GUCs set, a statement_timeout, and an always-rollback transaction. The kb.* views themselves
    enforce tenant isolation, so even a validator bypass can't read another workspace's rows.

Everything is fail-open at the edges: no LLM key / no kb views / any error -> a clean message, never
a crash or a leak.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from sqlalchemy import text

from ..core.config import settings
from ..core.database import engine

logger = logging.getLogger(__name__)

SCHEMA = "kb"
MAX_ROWS = 200
TIMEOUT_MS = 5000
MAX_SQL_RETRIES = 2          # LLM self-correction attempts after a failed query
_SUMMARY_ROW_CAP = 50        # rows serialized back to the model for the natural-language answer


# ── schema catalog ────────────────────────────────────────────────────────────────────────────

def catalog(db) -> str:
    """Introspect the kb.* views into a compact catalog for the SQL-writing prompt. Empty string when
    the views aren't present (migration not applied) — the caller then reports 'not available'."""
    rows = db.execute(text(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = :s ORDER BY table_name, ordinal_position"
    ), {"s": SCHEMA}).fetchall()
    by: dict[str, list[str]] = {}
    for tname, col, dtype in rows:
        by.setdefault(tname, []).append(f"{col} {dtype}")
    return "\n".join(f"{SCHEMA}.{t}({', '.join(cols)})" for t, cols in by.items())


# ── validation ────────────────────────────────────────────────────────────────────────────────

class UnsafeQuery(ValueError):
    """Raised when model-generated SQL is not a single tenant-safe read against kb.*"""


def validate_sql(sql: str, *, max_rows: int = MAX_ROWS) -> str:
    """Parse + harden model-generated SQL. Returns a normalized SELECT (LIMIT injected) or raises
    UnsafeQuery. The guarantees: exactly one statement; it is a read (SELECT/CTE/set-op); every
    referenced relation is in the ``kb`` schema (or a CTE defined in the same query)."""
    import sqlglot
    from sqlglot import exp

    if not (sql or "").strip():
        raise UnsafeQuery("empty query")
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except Exception as e:  # noqa: BLE001 - surface a clean message to the retry loop
        raise UnsafeQuery(f"could not parse SQL: {e}")
    if len(statements) != 1:
        raise UnsafeQuery("exactly one statement is allowed")
    stmt = statements[0]

    # Must be a read. SELECT (with/without CTE), or a set operation of selects.
    if stmt.key not in ("select", "union", "except", "intersect"):
        raise UnsafeQuery("only SELECT queries are allowed")
    # Defense in depth: no write/DDL node anywhere, and no raw Command (SET/COPY/VACUUM/etc.).
    forbidden = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop,
                 exp.Alter, exp.Command, exp.Grant if hasattr(exp, "Grant") else exp.Command)
    if stmt.find(*forbidden):
        raise UnsafeQuery("only read-only SELECT queries are allowed")

    # Every real table must live in the kb schema. CTE names (no schema) are allowed.
    cte_names = {c.alias_or_name.lower() for c in stmt.find_all(exp.CTE)}
    for tbl in stmt.find_all(exp.Table):
        schema = (tbl.db or "").lower()
        name = (tbl.name or "").lower()
        if schema == SCHEMA:
            continue
        if not schema and name in cte_names:
            continue
        ref = tbl.sql(dialect="postgres")
        raise UnsafeQuery(f"relation '{ref}' is not allowed — only {SCHEMA}.* views may be queried")

    # Cap result size: add a LIMIT when the outer query has none (set-ops keep their own).
    if isinstance(stmt, exp.Select) and not stmt.args.get("limit"):
        stmt = stmt.limit(max_rows)
    return stmt.sql(dialect="postgres")


# ── execution ─────────────────────────────────────────────────────────────────────────────────

def run(sql: str, repo_id, workspace_id=None, *, max_rows: int = MAX_ROWS, timeout_ms: int = TIMEOUT_MS) -> dict:
    """Validate then execute read-only on an ISOLATED connection: tenant GUCs set, SET ROLE
    kb_readonly (best-effort), statement_timeout, always rolled back. Returns
    {sql, columns, rows, row_count, truncated}. Raises UnsafeQuery on a bad query; DB errors propagate
    so the caller's self-correction loop can feed them back to the model."""
    safe = validate_sql(sql, max_rows=max_rows)
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.execute(text("SELECT set_config('statement_timeout', :t, true)"), {"t": str(int(timeout_ms))})
            conn.execute(text("SELECT set_config('app.repo_id', :r, true)"), {"r": str(repo_id or "")})
            conn.execute(text("SELECT set_config('app.workspace_id', :w, true)"),
                         {"w": str(workspace_id) if workspace_id else ""})
            try:
                conn.exec_driver_sql("SET LOCAL ROLE kb_readonly")
            except Exception:  # noqa: BLE001 - role optional; views + validator still enforce safety
                logger.debug("kb_readonly role unavailable; relying on validator + tenant-scoped views")
            result = conn.execute(text(safe))
            columns = list(result.keys())
            fetched = result.fetchmany(max_rows + 1)
            truncated = len(fetched) > max_rows
            rows = [_jsonable(r) for r in fetched[:max_rows]]
            return {"sql": safe, "columns": columns, "rows": rows,
                    "row_count": len(rows), "truncated": truncated}
        finally:
            trans.rollback()  # never persist anything; this path is read-only by contract


def _jsonable(row) -> list:
    out = []
    for v in row:
        out.append(v if isinstance(v, (str, int, float, bool, type(None))) else str(v))
    return out


# ── natural-language answer (agentic: generate -> run -> refine -> summarize) ────────────────────

_SQL_SYSTEM = (
    "You translate a question about a software project into ONE read-only PostgreSQL SELECT over the "
    "provided kb.* views, and nothing else. Rules: use ONLY tables in the `kb` schema, always "
    "schema-qualify them (kb.table); write a single SELECT (CTEs allowed); prefer explicit column "
    "lists and sensible aggregates; the views are already scoped to the caller's project, so do NOT "
    "add repository/workspace filters. Return ONLY the SQL — no prose, no code fences, no semicolon."
)

_ANSWER_SYSTEM = (
    "You answer a question using ONLY the SQL result rows provided (they are authoritative and already "
    "scoped to this project). Be concise and precise with names and counts. If the rows are empty, say "
    "no matching records were found. Do not invent data beyond the rows."
)


def _extract_sql(raw: Optional[str]) -> str:
    if not raw:
        return ""
    s = raw.strip()
    m = re.search(r"```(?:sql)?\s*(.+?)```", s, re.DOTALL | re.IGNORECASE)
    if m:
        s = m.group(1).strip()
    return s.rstrip(";").strip()


def _rows_markdown(columns: list, rows: list, cap: int = _SUMMARY_ROW_CAP) -> str:
    if not rows:
        return "(no rows)"
    head = " | ".join(columns)
    sep = " | ".join(["---"] * len(columns))
    body = "\n".join(" | ".join("" if c is None else str(c) for c in r) for r in rows[:cap])
    more = f"\n… ({len(rows) - cap} more rows)" if len(rows) > cap else ""
    return f"{head}\n{sep}\n{body}{more}"


def answer(db, question: str, repository, *, creds, document=None, max_retries: int = MAX_SQL_RETRIES) -> dict:
    """Full runtime pipeline: catalog -> LLM writes SQL -> validate + run -> on error feed it back and
    retry -> summarize the rows into a natural-language answer. Returns
    {answer, sql, columns, rows, row_count, citations} or {answer, error} on failure. Never raises.

    ``document`` (optional) is the spec/doc the question was asked from: its id/title are given to the
    model so 'this spec/document' questions filter by ``document_id`` (the comment/section/AC/review
    views expose it). Without it, queries are repo-wide."""
    from ..services.llm import call_llm

    question = (question or "").strip()
    if not question:
        return {"answer": "Ask a question about your project's data.", "error": "empty question"}
    schema = catalog(db)
    if not schema:
        return {"answer": "The structured-query layer isn't available yet.", "error": "kb schema missing"}
    if not getattr(creds, "api_key", None):
        return {"answer": "Data Q&A isn't configured for this workspace yet — set an API key in "
                          "workspace settings.", "error": "no api key"}

    doc_note = ""
    if document is not None:
        doc_note = (f"\nThe question was asked from document id='{document.id}' "
                    f"title='{getattr(document, 'title', '') or ''}'. If it refers to 'this spec/"
                    f"document', filter on document_id = '{document.id}' where that column exists.\n")
    convo = f"Available views (schema.table(columns)):\n{schema}\n{doc_note}\nQuestion: {question}\n\nSQL:"
    last_error = None
    for attempt in range(max_retries + 1):
        raw = call_llm(_SQL_SYSTEM, convo, model=creds.model, api_key=creds.api_key, stage="kb-query")
        sql = _extract_sql(raw)
        try:
            res = run(sql, repository.id, repository.workspace_id)
        except UnsafeQuery as e:
            last_error = f"rejected: {e}"
        except Exception as e:  # noqa: BLE001 - DB error (bad column/join/etc.) -> let the model fix it
            last_error = f"error: {str(e).splitlines()[0][:300]}"
        else:
            summary_user = (f"Question: {question}\n\nSQL:\n{res['sql']}\n\n"
                            f"Result rows:\n{_rows_markdown(res['columns'], res['rows'])}")
            nl = (call_llm(_ANSWER_SYSTEM, summary_user, model=creds.model, api_key=creds.api_key,
                           stage="kb-query") or "").strip()
            return {"answer": nl or "Query ran but produced no summary.", "sql": res["sql"],
                    "columns": res["columns"], "rows": res["rows"], "row_count": res["row_count"],
                    "truncated": res["truncated"], "citations": ["Project data"]}
        convo += (f"\n{sql}\n\nThat query failed ({last_error}). "
                  f"Return a corrected single SELECT over kb.* only. SQL:")

    return {"answer": "I couldn't build a working query for that. Try rephrasing, or ask about "
                      "comments, issues, documents, reviews, acceptance criteria, or activity.",
            "error": last_error}
