"""Beads integration — direct Dolt database connection."""

import os
import subprocess
import json
import random
import shutil
import uuid
from sqlalchemy import create_engine, text
from typing import Optional, List

# Dolt database path
BEADS_DIR = os.environ.get(
    "BEADS_DIR",
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))),
        ".beads",
        "embeddeddolt",
    ),
)

# Project root (parent of .beads/)
BEADS_PROJECT_ROOT = os.path.dirname(os.path.dirname(BEADS_DIR))

_dolt_engine = None


def get_dolt_engine():
    """Get SQLAlchemy engine for Dolt. Connects to dolt sql-server if running."""
    global _dolt_engine
    if _dolt_engine is None:
        # Try connecting to Dolt server (if running)
        try:
            _dolt_engine = create_engine(
                "mysql+pymysql://root@localhost:3306/ai_enalbed_git_project_management",
                pool_pre_ping=True,
                pool_recycle=300,
            )
            with _dolt_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return _dolt_engine
        except Exception:
            _dolt_engine = None
    return _dolt_engine


def dolt_query(sql: str, params: dict = None) -> list:
    """Run a SQL query against Dolt. Falls back to CLI if server not running."""
    engine = get_dolt_engine()
    if engine:
        with engine.connect() as conn:
            result = conn.execute(text(sql), params or {})
            return [dict(row._mapping) for row in result]

    # Fallback: use dolt sql CLI
    try:
        full_sql = sql
        if params:
            for k, v in params.items():
                full_sql = full_sql.replace(f":{k}", f"'{v}'")

        result = subprocess.run(
            ["dolt", "sql", "-q", full_sql, "-r", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=BEADS_DIR,
        )
        if result.returncode == 0:
            data = json.loads(result.stdout)
            return data.get("rows", []) if isinstance(data, dict) else data
    except Exception:
        pass
    return []


def dolt_execute(sql: str, params: dict = None) -> bool:
    """Execute a write query against Dolt."""
    engine = get_dolt_engine()
    if engine:
        with engine.connect() as conn:
            conn.execute(text(sql), params or {})
            conn.commit()
            return True

    # Fallback: CLI
    try:
        full_sql = sql
        if params:
            for k, v in params.items():
                full_sql = full_sql.replace(f":{k}", f"'{v}'")
        result = subprocess.run(
            ["dolt", "sql", "-q", full_sql],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=BEADS_DIR,
        )
        return result.returncode == 0
    except Exception:
        return False


def dolt_execute_rowcount(sql: str, params: dict = None) -> int:
    """Execute a write query and return the number of affected rows.
    In CLI fallback mode, returns -1 to signal that rowcount is unreliable
    (caller must verify the result independently)."""
    engine = get_dolt_engine()
    if engine:
        with engine.connect() as conn:
            result = conn.execute(text(sql), params or {})
            conn.commit()
            return result.rowcount

    # Fallback: CLI — return -1 to signal unreliable rowcount.
    # Caller is responsible for verifying the outcome (e.g. re-reading the row).
    try:
        full_sql = sql
        if params:
            for k, v in params.items():
                full_sql = full_sql.replace(f":{k}", f"'{v}'")
        result = subprocess.run(
            ["dolt", "sql", "-q", full_sql],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=BEADS_DIR,
        )
        return -1 if result.returncode == 0 else 0
    except Exception:
        return 0


def emit_event(
    issue_id: str,
    event_type: str,
    actor: str = "platform",
    old_value: str = None,
    new_value: str = None,
    comment: str = None,
) -> bool:
    """Write an event to the Dolt events table for activity tracking."""
    params = {
        "issue_id": issue_id,
        "event_type": event_type,
        "actor": actor,
    }
    cols = "issue_id, event_type, actor, created_at"
    vals = ":issue_id, :event_type, :actor, NOW()"

    if old_value is not None:
        cols += ", old_value"
        vals += ", :old_value"
        params["old_value"] = old_value
    if new_value is not None:
        cols += ", new_value"
        vals += ", :new_value"
        params["new_value"] = new_value
    if comment is not None:
        cols += ", comment"
        vals += ", :comment"
        params["comment"] = comment

    return dolt_execute(f"INSERT INTO events ({cols}) VALUES ({vals})", params)


class BeadsService:
    """Beads operations via direct Dolt SQL queries."""

    def is_available(self) -> bool:
        """Check if the Dolt database is accessible."""
        try:
            result = dolt_query("SELECT COUNT(*) as cnt FROM issues")
            return len(result) > 0
        except Exception:
            return False

    def create_bead(
        self,
        title: str,
        description: str = "",
        priority: int = 2,
        external_ref: str = None,
        spec_id: str = None,
        parent_id: str = None,
        bead_type: str = "task",
    ) -> dict:
        """Create a bead. Uses the bd CLI when available (native hierarchy + id
        allocation); otherwise falls back to a direct Dolt SQL insert so the
        in-app "create bead" path works in containers that ship dolt but not bd."""
        if not shutil.which("bd"):
            return self._create_bead_sql(
                title, description, priority, external_ref, spec_id, parent_id, bead_type
            )
        args = ["bd", "create", title, "-p", str(priority), "--type", bead_type]
        if description:
            args.extend(["--body", description[:500]])
        if parent_id:
            args.extend(["--parent", parent_id])
        if external_ref:
            args.extend(["--external-ref", external_ref])
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=10,
                cwd=BEADS_PROJECT_ROOT,
            )
            if result.returncode == 0:
                # Parse bead ID from output: "✓ Created issue: <ID> — <title>"
                output = result.stdout.strip()
                bead_id = None
                for line in output.split("\n"):
                    if "Created issue:" in line:
                        # Extract ID between "Created issue: " and " —"
                        part = line.split("Created issue:")[-1].strip()
                        bead_id = part.split("—")[0].strip().split()[0] if "—" in part else part.split()[0]
                        break
                if not bead_id:
                    bead_id = f"bd-{hash(title) & 0xFFFFFF:06x}"

                # Update external_ref and spec_id if provided
                if bead_id and (external_ref or spec_id):
                    updates = []
                    params = {}
                    if external_ref:
                        updates.append("external_ref = :external_ref")
                        params["external_ref"] = external_ref
                    if spec_id:
                        updates.append("spec_id = :spec_id")
                        params["spec_id"] = spec_id
                    if updates:
                        params["bead_id"] = bead_id
                        dolt_execute(
                            f"UPDATE issues SET {', '.join(updates)} WHERE id = :bead_id",
                            params,
                        )

                return {"ok": True, "bead_id": bead_id}
            return {"ok": False, "error": result.stderr.strip()}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def _project_prefix(self) -> str:
        """Derive the project id prefix from an existing top-level bead id."""
        rows = dolt_query(
            "SELECT id FROM issues WHERE id NOT LIKE '%.%' ORDER BY created_at ASC LIMIT 1"
        )
        if rows and rows[0].get("id"):
            return str(rows[0]["id"]).rsplit("-", 1)[0]
        return "bead"

    def _gen_bead_id(self, parent_id: str = None) -> str:
        """Generate a beads-compatible id: '<parent>.<n>' for children, or
        '<prefix>-<rand3>' for top-level (matching bd's id scheme)."""
        if parent_id:
            rows = dolt_query(
                "SELECT id FROM issues WHERE id LIKE :p", {"p": f"{parent_id}.%"}
            )
            max_n = 0
            for r in rows:
                suffix = str(r.get("id", "")).rsplit(".", 1)[-1]
                if suffix.isdigit():
                    max_n = max(max_n, int(suffix))
            return f"{parent_id}.{max_n + 1}"
        prefix = self._project_prefix()
        alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
        for _ in range(50):
            token = "".join(random.choice(alphabet) for _ in range(3))
            cand = f"{prefix}-{token}"
            if not dolt_query("SELECT id FROM issues WHERE id = :id", {"id": cand}):
                return cand
        return f"{prefix}-{uuid.uuid4().hex[:6]}"

    def _create_bead_sql(
        self,
        title: str,
        description: str = "",
        priority: int = 2,
        external_ref: str = None,
        spec_id: str = None,
        parent_id: str = None,
        bead_type: str = "task",
    ) -> dict:
        """Create a bead via direct Dolt SQL (bd CLI unavailable). The dotted id
        encodes parent/child hierarchy; NOT NULL text columns are defaulted to ''."""
        try:
            bead_id = self._gen_bead_id(parent_id)
            cols = [
                "id", "title", "description", "design", "acceptance_criteria",
                "notes", "status", "priority", "issue_type", "created_at", "updated_at",
            ]
            vals = [
                ":id", ":title", ":description", "''", "''",
                "''", "'open'", ":priority", ":issue_type", "NOW()", "NOW()",
            ]
            params = {
                "id": bead_id,
                "title": title,
                "description": description or "",
                "priority": int(priority),
                "issue_type": bead_type,
            }
            if external_ref:
                cols.append("external_ref")
                vals.append(":external_ref")
                params["external_ref"] = external_ref
            if spec_id:
                cols.append("spec_id")
                vals.append(":spec_id")
                params["spec_id"] = spec_id
            sql = f"INSERT INTO issues ({', '.join(cols)}) VALUES ({', '.join(vals)})"
            if not dolt_execute(sql, params):
                return {"ok": False, "error": "Dolt insert failed"}
            emit_event(bead_id, "created", actor="platform")
            return {"ok": True, "bead_id": bead_id}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def update_bead(self, bead_id: str, status: str = None, assignee: str = None, priority: str = None) -> bool:
        """Update a bead's status, assignee, or priority via SQL."""
        updates = []
        params = {"bead_id": bead_id}
        if status:
            updates.append("status = :status")
            params["status"] = status
        if assignee:
            updates.append("assignee = :assignee")
            params["assignee"] = assignee
        if priority is not None:
            updates.append("priority = :priority")
            params["priority"] = priority
        if not updates:
            return False
        return dolt_execute(
            f"UPDATE issues SET {', '.join(updates)} WHERE id = :bead_id", params
        )

    def get_ready_tasks(self) -> list:
        """Get tasks ready to work on (no blocking deps)."""
        return dolt_query("""
            SELECT id, title, description, status, assignee, priority,
                   external_ref, spec_id, created_at
            FROM ready_issues
            ORDER BY priority ASC, created_at ASC
        """)

    def get_bead(self, bead_id: str) -> dict:
        """Get a single bead by ID."""
        rows = dolt_query("SELECT * FROM issues WHERE id = :id", {"id": bead_id})
        return rows[0] if rows else None

    def get_activity_log(self, bead_id: str = None, limit: int = 50) -> list:
        """Get activity log from events table."""
        lim = int(limit)
        if bead_id:
            return dolt_query(
                f"""
                SELECT e.*, i.title as issue_title
                FROM events e
                JOIN issues i ON e.issue_id = i.id
                WHERE e.issue_id = :id
                ORDER BY e.created_at DESC LIMIT {lim}
                """,
                {"id": bead_id},
            )
        return dolt_query(
            f"""
            SELECT e.*, i.title as issue_title
            FROM events e
            JOIN issues i ON e.issue_id = i.id
            ORDER BY e.created_at DESC LIMIT {lim}
            """,
            {},
        )

    def get_dependencies(self, bead_id: str) -> list:
        """Get dependencies for a bead."""
        return dolt_query(
            """
            SELECT d.*, i.title as dep_title, i.status as dep_status
            FROM dependencies d
            JOIN issues i ON d.depends_on = i.id
            WHERE d.issue_id = :id
            """,
            {"id": bead_id},
        )

    def add_dependency(self, child_id: str, parent_id: str) -> bool:
        """Add a dependency: child is blocked by parent."""
        return dolt_execute(
            "INSERT INTO dependencies (issue_id, depends_on_issue_id, type, created_by) VALUES (:child, :parent, 'blocks', 'platform')",
            {"child": child_id, "parent": parent_id},
        )

    def find_by_external_ref(self, ref: str) -> dict:
        """Find a bead by external reference (our spec section ID)."""
        rows = dolt_query(
            "SELECT * FROM issues WHERE external_ref = :ref", {"ref": ref}
        )
        return rows[0] if rows else None

    def list_all(self, status: str = None) -> list:
        """List all beads, optionally filtered by status."""
        if status:
            return dolt_query(
                "SELECT * FROM issues WHERE status = :status ORDER BY priority, created_at",
                {"status": status},
            )
        return dolt_query("SELECT * FROM issues ORDER BY priority, created_at")

    def get_mappings(self) -> list:
        """Get all beads that have an external_ref (i.e. linked to our spec sections)."""
        return dolt_query(
            "SELECT id, title, external_ref, spec_id, status FROM issues WHERE external_ref IS NOT NULL"
        )


beads_service = BeadsService()
