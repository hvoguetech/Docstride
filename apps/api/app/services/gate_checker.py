"""Gate checker service -- evaluates transition conditions."""

from sqlalchemy.orm import Session

from ..models.issue import Issue
from ..models.document import Document, DocumentComment
from ..models.linked_pr import LinkedPullRequest
from ..models.reference import issue_document_table


class GateChecker:
    """Checks if an issue can transition between states."""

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

        if not gates:
            return {"allowed": True, "blockers": []}

        blockers = []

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
        else:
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
            DocumentComment.resolved == False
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


gate_checker = GateChecker()
