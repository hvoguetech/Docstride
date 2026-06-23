"""Spec staleness check (Postgres).

The Dolt-backed spec-transaction subsystem — section-level locking (lock/unlock/
force-unlock/get-section-locks), Dolt-HEAD snapshots, reconcile, and the old dolt_diff
``check_stale``/``pre_close_check`` — was removed in the Postgres consolidation final
teardown. It was vestigial: the live spec lock is ``Document.is_locked`` (Postgres,
enforced by the F13 claim gate and the F16 close gate via gate_checker), and staleness
now compares the run's captured ``AgentRun.spec_revision_id`` against the linked
``Document.current_revision_id``. The section locks stored state only in Dolt and had no
Postgres mirror or live consumer.

Only ``check_stale_pg`` survives, behind the ``spec_tx`` singleton that the close gate
(beads_api._gate_and_close_bead) and GET /agent/check-stale import.
"""


class SpecTransactionEngine:
    """Postgres spec-staleness check — the surviving piece of the former Dolt engine."""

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


spec_tx = SpecTransactionEngine()
