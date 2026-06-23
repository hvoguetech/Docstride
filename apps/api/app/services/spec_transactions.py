"""Spec Transaction Engine — MVCC for specifications using Dolt.

Provides versioned reads, section-level locking, change detection,
and conflict resolution for multi-agent spec-driven development.
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, List

from .beads import dolt_query, dolt_execute, dolt_execute_rowcount, beads_service, emit_event

logger = logging.getLogger(__name__)

# Lock TTL — sections locked longer than this are considered expired
LOCK_TTL_HOURS = 4


def _parse_metadata(raw_metadata) -> dict:
    """Safely parse metadata from a bead (may be dict, JSON string, or None)."""
    if raw_metadata is None:
        return {}
    if isinstance(raw_metadata, dict):
        return raw_metadata
    if isinstance(raw_metadata, str):
        try:
            return json.loads(raw_metadata)
        except (json.JSONDecodeError, ValueError):
            return {}
    return {}


def _get_parent_id(bead_id: str) -> str:
    """Derive parent spec ID from a section bead ID.
    e.g. 'epic.1.2' -> 'epic.1', 'epic.1' -> 'epic'."""
    return bead_id.rsplit(".", 1)[0] if "." in bead_id else bead_id


def _to_utc_aware(dt_value) -> Optional[datetime]:
    """Normalize any datetime-like value to a UTC-aware datetime.
    Handles: datetime objects, ISO strings, MySQL datetime strings, None."""
    if dt_value is None:
        return None
    if isinstance(dt_value, datetime):
        if dt_value.tzinfo is None:
            return dt_value.replace(tzinfo=timezone.utc)
        return dt_value.astimezone(timezone.utc)
    # String — try parsing
    s = str(dt_value).strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        logger.warning("Could not parse datetime value: %s", s)
        return None


def _is_lock_expired(metadata: dict) -> bool:
    """Check if a lock has exceeded the TTL."""
    locked_at = metadata.get("locked_at")
    if not locked_at:
        return True
    lock_time = _to_utc_aware(locked_at)
    if lock_time is None:
        logger.warning("Could not parse locked_at=%s for expiry check", locked_at)
        return False
    return datetime.now(timezone.utc) - lock_time > timedelta(hours=LOCK_TTL_HOURS)


class SpecTransactionEngine:
    """MVCC-like transaction management for specs stored in Dolt."""

    def snapshot_for_agent(self, bead_id: str, agent_name: str) -> dict:
        """Agent starts work — record which version of the spec they're reading.
        Returns the commit hash and spec content at this point in time."""

        # Get current Dolt HEAD commit
        try:
            commits = dolt_query("SELECT DOLT_HASHOF('HEAD') as hash")
            commit_hash = commits[0]["hash"] if commits else "unknown"
        except Exception:
            logger.warning("Could not get Dolt HEAD hash, using 'unknown'")
            commit_hash = "unknown"

        now_iso = datetime.now(timezone.utc).isoformat()

        # Record snapshot on the bead
        dolt_execute(
            "UPDATE issues SET metadata = JSON_SET(COALESCE(metadata, '{}'), "
            "'$.spec_snapshot', :hash, '$.snapshot_agent', :agent, "
            "'$.snapshot_at', :snap_time) "
            "WHERE id = :bead_id",
            {
                "hash": commit_hash,
                "agent": agent_name,
                "bead_id": bead_id,
                "snap_time": now_iso,
            },
        )

        # Auto-create a Dolt commit so dolt_diff can track this point
        try:
            dolt_execute(
                "CALL DOLT_COMMIT('-Am', :msg)",
                {"msg": f"snapshot by {agent_name} on {bead_id}"},
            )
        except Exception:
            logger.debug("DOLT_COMMIT after snapshot failed (may be no changes or embedded mode)")

        # Log activity
        emit_event(bead_id, "snapshot", actor=agent_name, new_value=commit_hash,
                   comment=f"Agent took spec snapshot at {commit_hash}")

        # Get the bead and its parent spec
        bead = beads_service.get_bead(bead_id)
        parent_id = _get_parent_id(bead_id)
        parent = beads_service.get_bead(parent_id) if parent_id != bead_id else bead

        return {
            "commit_hash": commit_hash,
            "bead_id": bead_id,
            "parent_spec": {
                "id": parent.get("id") if parent else None,
                "title": parent.get("title") if parent else None,
                "description": parent.get("description") if parent else None,
            },
            "section": {
                "id": bead.get("id") if bead else None,
                "title": bead.get("title") if bead else None,
                "description": bead.get("description") if bead else None,
            },
        }

    def check_stale(self, bead_id: str) -> dict:
        """Check if the spec has changed since the agent took a snapshot.
        Returns whether it's stale and what changed."""

        bead = beads_service.get_bead(bead_id)
        if not bead:
            return {"stale": False, "error": "Bead not found"}

        metadata = _parse_metadata(bead.get("metadata"))
        snapshot_hash = metadata.get("spec_snapshot")
        if not snapshot_hash:
            return {"stale": False, "reason": "No snapshot recorded — agent hasn't claimed this bead"}

        snapshot_agent = metadata.get("snapshot_agent")
        parent_id = _get_parent_id(bead_id)

        # Check if parent spec changed since snapshot via dolt_diff
        changes = []
        diff_available = True
        try:
            changes = dolt_query(
                "SELECT to_id, to_title, to_description, to_status, diff_type "
                "FROM dolt_diff(:snap, 'HEAD', 'issues') WHERE to_id = :parent_id",
                {"snap": snapshot_hash, "parent_id": parent_id},
            )
        except Exception as e:
            logger.warning(
                "dolt_diff failed for snapshot=%s bead=%s: %s — falling back to timestamp check",
                snapshot_hash, bead_id, e,
            )
            diff_available = False

        if changes:
            return {
                "stale": True,
                "bead_id": bead_id,
                "parent_id": parent_id,
                "snapshot_hash": snapshot_hash,
                "snapshot_agent": snapshot_agent,
                "changes": [
                    {
                        "field": "description" if c.get("to_description") else "status",
                        "diff_type": c.get("diff_type"),
                        "new_title": c.get("to_title"),
                    }
                    for c in changes
                ],
            }

        # Fallback: timestamp-based staleness check (always runs when dolt_diff
        # returned no changes or wasn't available)
        current = beads_service.get_bead(parent_id)
        if current:
            current_updated = current.get("updated_at")
            snapshot_at = metadata.get("snapshot_at")

            updated_dt = _to_utc_aware(current_updated)
            snapshot_dt = _to_utc_aware(snapshot_at)

            if updated_dt and snapshot_dt and updated_dt > snapshot_dt:
                return {
                    "stale": True,
                    "bead_id": bead_id,
                    "parent_id": parent_id,
                    "snapshot_hash": snapshot_hash,
                    "snapshot_agent": snapshot_agent,
                    "reason": "Parent spec updated after snapshot",
                    "diff_available": diff_available,
                    "changes": [
                        {
                            "field": "updated_at",
                            "was": str(snapshot_at),
                            "now": str(current_updated),
                        }
                    ],
                }

        return {
            "stale": False,
            "bead_id": bead_id,
            "parent_id": parent_id,
            "snapshot_hash": snapshot_hash,
            "snapshot_agent": snapshot_agent,
        }

    def check_stale_pg(self, db, issue) -> dict:
        """Postgres staleness (P4): did the spec move under the agent since they claimed it?

        The agent's claim records the linked spec's revision on its AgentRun
        (run_lifecycle.bind_bead -> spec_revision_id). Stale iff that captured revision's
        Document has since advanced to a newer current_revision_id. Fail-open: no captured
        revision / missing rows -> not stale (so this never blocks a close on missing data).
        """
        from ..models.agent_trace import AgentRun, RunBead
        from ..models.document import Document, DocumentRevision

        if issue is None:
            return {"stale": False, "reason": "no issue"}

        # Evaluate staleness against the CLOSING agent's working revision, i.e. the run of
        # the agent currently holding the claim (issue.locked_by_id) — NOT the global latest
        # run. This stops a stray re-claim by another session from re-baselining away a real
        # staleness (the F16 gate would otherwise let it through). Fall back to the latest
        # capturing run when the issue isn't locked to a known agent. (id tiebreak because
        # started_at is transaction-constant.)
        base = (
            db.query(AgentRun)
            .join(RunBead, RunBead.run_id == AgentRun.id)
            .filter(RunBead.issue_id == issue.id, AgentRun.spec_revision_id.isnot(None))
            .order_by(AgentRun.started_at.desc(), AgentRun.id.desc())
        )
        run = None
        locker_id = getattr(issue, "locked_by_id", None)
        if locker_id is not None:
            run = base.filter(AgentRun.agent_user_id == locker_id).first()
        if run is None:
            run = base.first()
        if run is None or run.spec_revision_id is None:
            return {"stale": False, "reason": "no captured spec revision"}

        rev = db.get(DocumentRevision, run.spec_revision_id)
        if rev is None:
            return {"stale": False, "reason": "captured revision missing"}
        doc = db.get(Document, rev.document_id)
        if doc is None or doc.current_revision_id is None:
            return {"stale": False, "reason": "document missing or unversioned"}

        if doc.current_revision_id != run.spec_revision_id:
            return {
                "stale": True,
                "issue_id": str(issue.id),
                "document_id": str(doc.id),
                "snapshot_revision_id": str(run.spec_revision_id),
                "current_revision_id": str(doc.current_revision_id),
                "changes": [{
                    "field": "document",
                    "was": str(run.spec_revision_id),
                    "now": str(doc.current_revision_id),
                }],
            }
        return {"stale": False, "issue_id": str(issue.id), "document_id": str(doc.id)}

    def lock_section(self, section_bead_id: str, agent_name: str) -> dict:
        """Lock a specific section (child bead) for an agent.
        Uses atomic UPDATE to prevent TOCTOU race conditions."""

        bead = beads_service.get_bead(section_bead_id)
        if not bead:
            return {"locked": False, "error": "Section not found"}

        # Check for expired lock first
        metadata = _parse_metadata(bead.get("metadata"))
        current_lock = metadata.get("locked_by")
        if current_lock and current_lock != agent_name and _is_lock_expired(metadata):
            logger.info(
                "Lock on %s by %s has expired (TTL=%dh), allowing override by %s",
                section_bead_id, current_lock, LOCK_TTL_HOURS, agent_name,
            )
            # Clear expired lock so the atomic UPDATE below can succeed
            dolt_execute(
                "UPDATE issues SET pinned = 0, metadata = JSON_REMOVE(COALESCE(metadata, '{}'), "
                "'$.locked_by', '$.locked_at') "
                "WHERE id = :id",
                {"id": section_bead_id},
            )

        # Atomic lock: only succeeds if section is unlocked OR already locked by this agent
        rows_affected = dolt_execute_rowcount(
            "UPDATE issues SET pinned = 1, metadata = JSON_SET(COALESCE(metadata, '{}'), "
            "'$.locked_by', :agent, '$.locked_at', :lock_time) "
            "WHERE id = :id AND ("
            "  JSON_EXTRACT(metadata, '$.locked_by') IS NULL "
            "  OR JSON_EXTRACT(metadata, '$.locked_by') = :agent "
            "  OR pinned = 0"
            ")",
            {
                "agent": agent_name,
                "id": section_bead_id,
                "lock_time": datetime.now(timezone.utc).isoformat(),
            },
        )

        if rows_affected != 0:
            # rows_affected == -1 means CLI fallback (unreliable rowcount) — must verify
            # rows_affected > 0 means server mode (reliable) — still verify for safety
            refreshed = beads_service.get_bead(section_bead_id)
            if refreshed:
                m = _parse_metadata(refreshed.get("metadata"))
                actual_holder = m.get("locked_by")
                if actual_holder == agent_name:
                    logger.info("Section %s locked by %s", section_bead_id, agent_name)
                    emit_event(section_bead_id, "section_locked", actor=agent_name,
                               comment=f"Section locked by {agent_name}")
                    return {"locked": True, "section_id": section_bead_id, "locked_by": agent_name}
                elif actual_holder:
                    logger.warning(
                        "Lock verification failed: %s tried to lock %s but held by %s",
                        agent_name, section_bead_id, actual_holder,
                    )
                    return {
                        "locked": False,
                        "error": f"Section already locked by {actual_holder}",
                        "locked_by": actual_holder,
                    }

            # rows_affected > 0 from server but no bead found on re-read — trust the server
            if rows_affected > 0:
                logger.info("Section %s locked by %s (unverified)", section_bead_id, agent_name)
                return {"locked": True, "section_id": section_bead_id, "locked_by": agent_name}

        # Lock failed — someone else holds it
        bead = beads_service.get_bead(section_bead_id)
        metadata = _parse_metadata(bead.get("metadata") if bead else None)
        holder = metadata.get("locked_by", "unknown")
        logger.info(
            "Lock on %s denied for %s — held by %s", section_bead_id, agent_name, holder,
        )
        return {
            "locked": False,
            "error": f"Section already locked by {holder}",
            "locked_by": holder,
        }

    def unlock_section(self, section_bead_id: str, agent_name: str) -> dict:
        """Unlock a section. Only the lock holder (or force) can unlock."""

        # Atomic unlock: only succeeds if this agent holds the lock
        rows_affected = dolt_execute_rowcount(
            "UPDATE issues SET pinned = 0, metadata = JSON_REMOVE(COALESCE(metadata, '{}'), "
            "'$.locked_by', '$.locked_at') "
            "WHERE id = :id AND JSON_EXTRACT(metadata, '$.locked_by') = :agent",
            {"id": section_bead_id, "agent": agent_name},
        )

        if rows_affected > 0:
            logger.info("Section %s unlocked by %s", section_bead_id, agent_name)
            emit_event(section_bead_id, "section_unlocked", actor=agent_name,
                       comment=f"Section unlocked by {agent_name}")
            return {"unlocked": True, "section_id": section_bead_id}

        # Check why it failed
        bead = beads_service.get_bead(section_bead_id)
        if not bead:
            return {"unlocked": False, "error": "Section not found"}

        metadata = _parse_metadata(bead.get("metadata"))
        holder = metadata.get("locked_by")
        if not holder:
            return {"unlocked": True, "section_id": section_bead_id, "note": "Was already unlocked"}

        logger.warning(
            "Unlock denied: %s tried to unlock %s but it's held by %s",
            agent_name, section_bead_id, holder,
        )
        return {
            "unlocked": False,
            "error": f"Section is locked by {holder}, not {agent_name}",
            "locked_by": holder,
        }

    def force_unlock_section(self, section_bead_id: str, reason: str = "") -> dict:
        """Admin/system force-unlock regardless of holder.
        Caller must verify admin permissions before invoking."""

        bead = beads_service.get_bead(section_bead_id)
        previous_holder = None
        if bead:
            metadata = _parse_metadata(bead.get("metadata"))
            previous_holder = metadata.get("locked_by")

        dolt_execute(
            "UPDATE issues SET pinned = 0, metadata = JSON_REMOVE(COALESCE(metadata, '{}'), "
            "'$.locked_by', '$.locked_at') "
            "WHERE id = :id",
            {"id": section_bead_id},
        )
        logger.info(
            "Section %s force-unlocked (was held by %s). Reason: %s",
            section_bead_id, previous_holder or "nobody", reason,
        )
        emit_event(section_bead_id, "section_force_unlocked", actor="admin",
                   old_value=previous_holder, comment=reason or "Force unlocked by admin")
        return {
            "unlocked": True,
            "section_id": section_bead_id,
            "forced": True,
            "previous_holder": previous_holder,
        }

    def reconcile(self, bead_id: str, agent_name: str) -> dict:
        """Agent acknowledges spec changes and takes a fresh snapshot.
        Use after check_stale returns stale=True and agent has re-read the spec."""

        # Verify this agent is the one who snapshotted this bead
        bead = beads_service.get_bead(bead_id)
        if bead:
            metadata = _parse_metadata(bead.get("metadata"))
            original_agent = metadata.get("snapshot_agent")
            if original_agent and original_agent != agent_name:
                logger.warning(
                    "Reconcile on %s: agent %s is overriding snapshot from %s",
                    bead_id, agent_name, original_agent,
                )

        stale_info = self.check_stale(bead_id)

        # Take a fresh snapshot (this also emits its own event)
        snapshot = self.snapshot_for_agent(bead_id, agent_name)

        if stale_info.get("stale"):
            emit_event(bead_id, "reconciled", actor=agent_name,
                       comment=f"Agent reconciled after spec change. New snapshot: {snapshot['commit_hash']}")

        return {
            "reconciled": True,
            "bead_id": bead_id,
            "was_stale": stale_info.get("stale", False),
            "previous_changes": stale_info.get("changes", []),
            "new_snapshot": snapshot["commit_hash"],
        }

    def pre_close_check(self, bead_id: str, require_spec_locked: bool = True) -> dict:
        """Gate check before an agent can close a bead.
        Verifies: (1) spec isn't stale, (2) parent spec is locked, (3) all ACs are met with evidence."""

        # Gate 1: Staleness
        stale_check = self.check_stale(bead_id)
        if stale_check.get("stale"):
            return {
                "allowed": False,
                "reason": "spec_stale",
                "message": "Spec has changed since you started. Re-read the spec and reconcile.",
                "changes": stale_check.get("changes", []),
            }

        # Gate 2: Parent spec locked
        if require_spec_locked:
            parent_id = _get_parent_id(bead_id)
            parent = beads_service.get_bead(parent_id)
            if parent and not parent.get("pinned"):
                return {
                    "allowed": False,
                    "reason": "spec_unlocked",
                    "message": "Parent spec is not locked. Spec should be locked during development.",
                }

        # Gate 3: All acceptance criteria met with evidence
        bead = beads_service.get_bead(bead_id)
        if bead:
            metadata = _parse_metadata(bead.get("metadata"))
            ac_list = metadata.get("acceptance_criteria", [])

            if ac_list:
                unmet = [ac for ac in ac_list if ac.get("status") == "not_met"]
                missing_evidence = [
                    ac for ac in ac_list
                    if ac.get("status") in ("met", "waived") and not ac.get("evidence")
                ]

                if unmet:
                    return {
                        "allowed": False,
                        "reason": "ac_not_met",
                        "message": f"{len(unmet)} acceptance criteria are not met.",
                        "unmet": [{"id": ac.get("id"), "description": ac.get("description")} for ac in unmet],
                    }

                if missing_evidence:
                    return {
                        "allowed": False,
                        "reason": "ac_missing_evidence",
                        "message": f"{len(missing_evidence)} acceptance criteria are marked met/waived but have no evidence.",
                        "missing_evidence": [
                            {"id": ac.get("id"), "description": ac.get("description")} for ac in missing_evidence
                        ],
                    }

        return {"allowed": True}

    def get_section_locks(self, spec_bead_id: str) -> list:
        """Get all section locks for a spec, including TTL status."""

        sections = dolt_query(
            "SELECT id, title, status, assignee, pinned, metadata "
            "FROM issues WHERE id LIKE :prefix AND id NOT LIKE :deeper",
            {"prefix": spec_bead_id + ".%", "deeper": spec_bead_id + ".%.%"},
        )

        results = []
        for s in sections:
            metadata = _parse_metadata(s.get("metadata"))
            locked_by = metadata.get("locked_by")
            expired = _is_lock_expired(metadata) if locked_by else False

            results.append({
                "id": s.get("id"),
                "title": s.get("title"),
                "status": s.get("status"),
                "assignee": s.get("assignee"),
                "locked": bool(s.get("pinned")) and not expired,
                "locked_by": locked_by,
                "lock_expired": expired if locked_by else None,
                "locked_at": metadata.get("locked_at"),
            })

        return results


spec_tx = SpecTransactionEngine()
