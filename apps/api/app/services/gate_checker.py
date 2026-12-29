"""Gate checker service -- evaluates transition conditions."""

from sqlalchemy.orm import Session

from ..models.issue import Issue
from ..models.document import (
    Document, DocumentComment, SpecSection, AcceptanceCriterion, ACStatus, SPEC_CLAIMABLE_READINESS,
)
from ..models.linked_pr import LinkedPullRequest
from ..models.reference import issue_document_table


class GateChecker:
    """Checks if an issue can transition between states."""

    # States that mean "this work is finished". Closing into any of these is the
    # BACK door the spec system must guard, not just the front door (claiming).
    CLOSE_STATES = {"closed", "completed"}

    # Baseline spec invariants enforced regardless of configured gate rows. These
    # close the no-gate-row bypass: a spec-linked issue can no longer slip closed
    # just because no TransitionGate happens to match. Configured gates remain
    # additive on top of this. Keyed by to_state so it is trivial to extend.
    BASELINE_CONDITIONS = {
        "closed": [{"type": "all_acceptance_criteria_met"}],
        "completed": [{"type": "all_acceptance_criteria_met"}],
    }

    def check_transition(self, issue: Issue, to_state: str, db: Session) -> dict:
        """Check all gates for a transition.

        Returns:
            dict with keys:
                allowed (bool): whether the transition is allowed
                blockers (list): list of blocker dicts if not allowed
        """
        from ..models.gate import TransitionGate

        from_state = str(issue.state.value) if hasattr(issue.state, 'value') else str(issue.state)

        # Find matching gates (matching from_state or wildcard "*")
        gates = db.query(TransitionGate).filter(
            TransitionGate.repository_id == issue.repository_id,
            TransitionGate.enabled == True,
            TransitionGate.to_state == to_state,
            (TransitionGate.from_state == from_state) | (TransitionGate.from_state == "*")
        ).all()

        blockers = []

        # 1) Configured gates (data-driven, repo-specific, fully additive).
        for gate in gates:
            for condition in (gate.conditions or []):
                result = self._check_condition(condition, issue, db)
                if not result["passed"]:
                    blockers.append({
                        "gate": gate.name,
                        "condition": condition.get("type"),
                        "message": result["message"],
                        "details": result.get("details", {}),
                    })

        # 2) Baseline spec invariants — the back-door guard. When closing a
        # spec-linked issue, ALWAYS apply the baseline conditions even if no gate
        # row is configured. Only fires when the issue actually has spec docs with
        # sections + ACs, so non-spec issues are unaffected. Skip any condition
        # already covered by a configured gate above to avoid duplicate blockers.
        if to_state in self.CLOSE_STATES and self._has_spec_with_criteria(issue, db):
            already_checked = {
                cond.get("type")
                for gate in gates
                for cond in (gate.conditions or [])
            }
            for condition in self.BASELINE_CONDITIONS.get(to_state, []):
                if condition.get("type") in already_checked:
                    continue
                result = self._check_condition(condition, issue, db)
                if not result["passed"]:
                    blockers.append({
                        "gate": "baseline_spec_invariant",
                        "condition": condition.get("type"),
                        "message": result["message"],
                        "details": result.get("details", {}),
                    })

        # 3) Open subtasks — a parent isn't done while any of its subtasks is still open (every close path
        # comes through here: PATCH, update_issue, close_work, automations). Close or cancel them first.
        if to_state in self.CLOSE_STATES:
            from .rounds import open_subtasks
            still = open_subtasks(db, issue)
            if still:
                blockers.append({
                    "gate": "baseline_subtasks",
                    "condition": "subtasks_closed",
                    "message": f"{len(still)} subtask{'s' if len(still) != 1 else ''} still open: "
                               + ", ".join(f"#{c.number}" for c in still[:10]) + (" …" if len(still) > 10 else ""),
                    "details": {"open_subtasks": [c.number for c in still]},
                })

        return {
            "allowed": len(blockers) == 0,
            "blockers": blockers,
        }

    def _check_condition(self, condition: dict, issue: Issue, db: Session) -> dict:
        """Dispatch to the appropriate condition checker."""
        cond_type = condition.get("type", "")
        params = condition.get("params", {})

        if cond_type == "document_approved":
            return self._check_document_approved(issue, params, db)
        elif cond_type == "all_docs_approved":
            return self._check_all_docs_approved(issue, db)
        elif cond_type == "has_linked_pr":
            return self._check_has_linked_pr(issue, params, db)
        elif cond_type == "has_linked_document":
            return self._check_has_linked_document(issue, db)
        elif cond_type == "all_comments_resolved":
            return self._check_all_comments_resolved(issue, db)
        elif cond_type == "has_assignee":
            return self._check_has_assignee(issue, db)
        elif cond_type == "has_acceptance_criteria":
            return self._check_has_acceptance_criteria(issue, db)
        elif cond_type == "all_acceptance_criteria_met":
            return self._check_all_acceptance_criteria_met(issue, db)
        elif cond_type == "spec_ready":
            return self._check_spec_ready(issue, db)
        elif cond_type == "spec_locked":
            return self._check_spec_locked(issue, db)
        elif cond_type == "ci_passed":
            return self._check_ci_passed(issue, db)
        else:
            return {"passed": True, "message": ""}

    def _check_ci_passed(self, issue: Issue, db: Session) -> dict:
        """No-op: the CI feature was removed. Kept so gate configs that still reference
        ``ci_passed`` keep working — the condition always passes. (No longer offered for new
        gates in GET /gates/conditions.)"""
        return {"passed": True, "message": ""}

    def _check_document_approved(self, issue: Issue, params: dict, db: Session) -> dict:
        """Check that a specific document (by title match) is approved."""
        title_contains = params.get("title_contains", "")

        docs = db.query(Document).join(issue_document_table).filter(
            issue_document_table.c.issue_id == issue.id
        ).all()

        matching = (
            [d for d in docs if title_contains.lower() in (d.title or "").lower()]
            if title_contains
            else docs
        )

        if not matching:
            return {
                "passed": False,
                "message": f"No document matching '{title_contains}' is linked to this issue",
                "details": {"title_contains": title_contains},
            }

        unapproved = [d for d in matching if d.review_status != "approved"]
        if unapproved:
            doc = unapproved[0]
            return {
                "passed": False,
                "message": f"Document '{doc.title}' is not approved (status: {doc.review_status or 'no review'})",
                "details": {"document": doc.title, "status": doc.review_status},
            }

        return {"passed": True, "message": ""}

    def _check_all_docs_approved(self, issue: Issue, db: Session) -> dict:
        """Check that all linked documents are approved."""
        docs = db.query(Document).join(issue_document_table).filter(
            issue_document_table.c.issue_id == issue.id
        ).all()

        if not docs:
            return {"passed": True, "message": ""}  # No docs = no requirement

        unapproved = [d for d in docs if d.review_status != "approved"]
        if unapproved:
            names = ", ".join(d.title for d in unapproved[:3])
            return {
                "passed": False,
                "message": f"Documents not yet approved: {names}",
                "details": {"unapproved_count": len(unapproved)},
            }

        return {"passed": True, "message": ""}

    def _check_has_linked_pr(self, issue: Issue, params: dict, db: Session) -> dict:
        """Check that the issue has a linked PR, optionally with a required state."""
        query = db.query(LinkedPullRequest).filter(
            LinkedPullRequest.issue_id == issue.id
        )
        required_state = params.get("state")
        if required_state:
            query = query.filter(LinkedPullRequest.state == required_state)

        if query.count() == 0:
            state_msg = f" with state '{required_state}'" if required_state else ""
            return {
                "passed": False,
                "message": f"No linked pull request{state_msg} found",
            }

        return {"passed": True, "message": ""}

    def _check_has_linked_document(self, issue: Issue, db: Session) -> dict:
        """Check that the issue has at least one linked document."""
        count = db.query(issue_document_table).filter(
            issue_document_table.c.issue_id == issue.id
        ).count()

        if count == 0:
            return {"passed": False, "message": "No documents linked to this issue"}

        return {"passed": True, "message": ""}

    def _check_all_comments_resolved(self, issue: Issue, db: Session) -> dict:
        """Check that all comments on linked documents are resolved."""
        docs = db.query(Document).join(issue_document_table).filter(
            issue_document_table.c.issue_id == issue.id
        ).all()
        doc_ids = [d.id for d in docs]

        if not doc_ids:
            return {"passed": True, "message": ""}

        unresolved = db.query(DocumentComment).filter(
            DocumentComment.document_id.in_(doc_ids),
            DocumentComment.resolved == False,
            DocumentComment.pending.is_(False),   # an unsubmitted review draft doesn't block
        ).count()

        if unresolved > 0:
            return {
                "passed": False,
                "message": f"{unresolved} unresolved comment(s) on linked documents",
            }

        return {"passed": True, "message": ""}

    def _check_has_assignee(self, issue: Issue, db: Session) -> dict:
        """Check that the issue has at least one assignee."""
        if not issue.assignees or len(issue.assignees) == 0:
            return {"passed": False, "message": "Issue has no assignee"}

        return {"passed": True, "message": ""}

    # ── Spec Gate & Lock (F13) conditions ──

    def _linked_docs(self, issue: Issue, db: Session) -> list:
        # atlas #355: when the issue has a designated PRIMARY spec, that document alone drives
        # the gate (its ACs / readiness / lock). Secondary references don't gate. When no primary
        # is set (the default for existing issues), fall back to every linked doc — unchanged.
        base = db.query(Document).join(
            issue_document_table, issue_document_table.c.document_id == Document.id
        ).filter(issue_document_table.c.issue_id == issue.id)
        primary = base.filter(issue_document_table.c.is_primary.is_(True)).all()
        if primary:
            return primary
        return base.all()

    def _check_has_acceptance_criteria(self, issue: Issue, db: Session) -> dict:
        """Every section of the issue's linked spec(s) must have >=1 acceptance
        criterion. This is the PM accountability bar — a spec with sections but no
        ACs is not agent-ready."""
        docs = self._linked_docs(issue, db)
        if not docs:
            return {"passed": False, "message": "No spec document linked to this issue"}

        # Prose/narrative sections (Goal, Risks, Open questions, …) carry no testable behavior, and
        # sections a document type's template marks OPTIONAL are exempt too — only requirement
        # sections must have ACs (spec #372). Classified per document (each may be a different type).
        import re as _re
        from .spec_body_parse import is_prose_section
        from . import document_template as _dt

        any_section = False
        missing = []
        for doc in docs:
            slug = doc.category.slug if getattr(doc, "category", None) else None
            all_titles, required_titles = _dt.template_title_sets(
                db, slug, getattr(doc, "repository", None))
            for sec in db.query(SpecSection).filter(SpecSection.document_id == doc.id).all():
                any_section = True
                if is_prose_section(sec.title):
                    continue
                n = _re.sub(r"\s+", " ", (sec.title or "").strip().lower())
                if n in all_titles and n not in required_titles:   # optional in the type's template
                    continue
                ac_count = db.query(AcceptanceCriterion).filter(
                    AcceptanceCriterion.section_id == sec.id
                ).count()
                if ac_count == 0:
                    missing.append(sec.title)
        if not any_section:
            return {"passed": False, "message": "Linked spec has no sections"}

        if missing:
            names = ", ".join(missing[:3])
            return {
                "passed": False,
                "message": f"{len(missing)} section(s) missing acceptance criteria: {names}",
                "details": {"sections_missing_ac": len(missing)},
            }

        return {"passed": True, "message": ""}

    def _spec_sections(self, issue: Issue, db: Session) -> list:
        """SpecSection rows the issue's acceptance criteria live under.

        Scoping: if any section is linked DIRECTLY to this issue (``linked_issue_id`` —
        e.g. a plan-created story's section, atlas #312), the issue is verified by ITS OWN
        acceptance criteria only, not the whole spec's. Otherwise (a spec/epic issue with no
        per-issue section) fall back to every section of the linked spec doc(s) — so an epic
        still gates on all its stories' ACs and ordinary spec issues are unchanged.
        """
        docs = self._linked_docs(issue, db)
        if not docs:
            return []
        doc_ids = [d.id for d in docs]
        own = db.query(SpecSection).filter(
            SpecSection.document_id.in_(doc_ids),
            SpecSection.linked_issue_id == issue.id,
        ).all()
        if own:
            return own
        return db.query(SpecSection).filter(
            SpecSection.document_id.in_(doc_ids)
        ).all()

    def _has_spec_with_criteria(self, issue: Issue, db: Session) -> bool:
        """True if the issue is linked to spec doc(s) that have at least one section
        carrying at least one acceptance criterion. Used to decide whether baseline
        spec invariants apply — non-spec issues (no docs, or specs with no ACs) are
        left untouched so this guard never blocks ordinary issues."""
        sections = self._spec_sections(issue, db)
        if not sections:
            return False
        section_ids = [s.id for s in sections]
        ac_count = db.query(AcceptanceCriterion).filter(
            AcceptanceCriterion.section_id.in_(section_ids)
        ).count()
        return ac_count > 0

    def _check_all_acceptance_criteria_met(self, issue: Issue, db: Session) -> dict:
        """Every acceptance criterion on the issue's linked spec(s) must be satisfied
        before the work can close.

        Source of truth: the POSTGRES AcceptanceCriterion table (via linked
        Documents -> SpecSections -> AcceptanceCriterion), NOT bead metadata JSON.
        This reconciles the dual store — the close gate now reads the same rows the
        API CRUD writes.

        PASS only when:
          * there is >= 1 acceptance criterion across the linked spec(s), AND
          * every AC is status 'met' or 'waived' (none 'not_met'), AND
          * every 'met' AC carries non-empty evidence.
        ('waived' ACs do not require evidence — a waiver is the recorded rationale.)
        Blockers name the offending criteria so the closer knows what to fix.
        """
        sections = self._spec_sections(issue, db)
        if not sections:
            return {
                "passed": False,
                "message": "No spec section linked to this issue — cannot verify acceptance criteria",
            }

        section_ids = [s.id for s in sections]
        criteria = db.query(AcceptanceCriterion).filter(
            AcceptanceCriterion.section_id.in_(section_ids)
        ).all()

        if not criteria:
            return {
                "passed": False,
                "message": "Linked spec has no acceptance criteria to satisfy",
            }

        def _ac_status(ac) -> str:
            return ac.status.value if hasattr(ac.status, "value") else str(ac.status)

        def _label(ac) -> str:
            desc = (ac.description or "").strip()
            short = desc[:60] + ("…" if len(desc) > 60 else "")
            return short or str(ac.id)

        not_met = [ac for ac in criteria if _ac_status(ac) == ACStatus.not_met.value]
        missing_evidence = [
            ac for ac in criteria
            if _ac_status(ac) == ACStatus.met.value and not (ac.evidence or "").strip()
        ]

        if not_met or missing_evidence:
            parts = []
            if not_met:
                parts.append(f"{len(not_met)} not met: " + "; ".join(_label(ac) for ac in not_met[:3]))
            if missing_evidence:
                parts.append(
                    f"{len(missing_evidence)} met without evidence: "
                    + "; ".join(_label(ac) for ac in missing_evidence[:3])
                )
            return {
                "passed": False,
                "message": "Acceptance criteria not satisfied — " + " | ".join(parts),
                "details": {
                    "total": len(criteria),
                    "not_met": [str(ac.id) for ac in not_met],
                    "met_without_evidence": [str(ac.id) for ac in missing_evidence],
                },
            }

        return {"passed": True, "message": ""}

    def _check_spec_ready(self, issue: Issue, db: Session) -> dict:
        """All linked spec docs must be approved: readiness 'agent_ready', or 'in_progress'
        because another issue sharing the spec already started (SPEC_CLAIMABLE_READINESS).
        Requires at least one linked doc (you cannot be ready without a spec)."""
        docs = self._linked_docs(issue, db)
        if not docs:
            return {"passed": False, "message": "No spec document linked to this issue"}

        not_ready = [d for d in docs if (d.readiness or "draft") not in SPEC_CLAIMABLE_READINESS]
        if not_ready:
            names = ", ".join(f"{d.title} ({d.readiness or 'draft'})" for d in not_ready[:3])
            return {
                "passed": False,
                "message": f"Spec not agent_ready: {names}",
                "details": {"not_ready_count": len(not_ready)},
            }

        return {"passed": True, "message": ""}

    def _check_spec_locked(self, issue: Issue, db: Session) -> dict:
        """All linked spec docs must be locked (content frozen for agent work)."""
        docs = self._linked_docs(issue, db)
        if not docs:
            return {"passed": False, "message": "No spec document linked to this issue"}

        unlocked = [d for d in docs if not d.is_locked]
        if unlocked:
            names = ", ".join(d.title for d in unlocked[:3])
            return {
                "passed": False,
                "message": f"Spec not locked: {names}",
                "details": {"unlocked_count": len(unlocked)},
            }

        return {"passed": True, "message": ""}

    # ── Readiness lifecycle (F16): make 'done' reachable on successful close ──

    def advance_specs_to_done(self, issue: Issue, db: Session) -> list:
        """On a SUCCESSFUL close of a spec-linked issue, advance each linked spec
        Document.readiness to 'done'.

        This closes the previously-terminal-unreachable 'done' state: nothing else
        set it. The advance is only applied from a state that may legally reach
        'done' per SPEC_READINESS_TRANSITIONS (today: 'in_progress'). 'agent_ready'
        is normalised through 'in_progress' first so a close that skipped the claim
        step still lands cleanly on 'done' without violating the transition table.

        A spec shared with OTHER still-open issues (e.g. sibling subtasks of one PRD)
        is left as it is: it is only done when the last open issue linked to it closes.
        Otherwise closing the first sibling would mark the spec done and lock every
        remaining sibling out of the claim gate.

        Mutates Document.readiness in the session but does NOT commit — the caller
        owns the transaction so readiness lands atomically with the state change.
        Returns the list of documents advanced (for logging / handoff).
        """
        from ..models.document import SPEC_READINESS_TRANSITIONS
        from ..models.issue import IssueState

        advanced = []
        for doc in self._linked_docs(issue, db):
            others_open = (
                db.query(Issue.id)
                .join(issue_document_table, issue_document_table.c.issue_id == Issue.id)
                .filter(issue_document_table.c.document_id == doc.id,
                        Issue.id != issue.id,
                        Issue.state != IssueState.CLOSED)
                .first()
            )
            if others_open is not None:
                continue
            current = doc.readiness or "draft"
            # Normalise agent_ready -> in_progress when 'done' isn't directly
            # reachable but is reachable via in_progress (close without a claim).
            if current == "agent_ready" and \
                    "done" not in SPEC_READINESS_TRANSITIONS.get(current, set()) and \
                    "in_progress" in SPEC_READINESS_TRANSITIONS.get(current, set()) and \
                    "done" in SPEC_READINESS_TRANSITIONS.get("in_progress", set()):
                current = "in_progress"
                doc.readiness = current
            if "done" in SPEC_READINESS_TRANSITIONS.get(current, set()):
                doc.readiness = "done"
                advanced.append(doc)
        return advanced


gate_checker = GateChecker()
