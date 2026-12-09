"""Automation engine - evaluates rules and executes actions."""

import os
import re
from sqlalchemy.orm import Session
from sqlalchemy.sql import func

from ..models.automation import AutomationRule, AutomationExecution
from ..models.issue import Issue, Label, Comment, Milestone
from ..models.user import User
from ..models.project import ProjectCard, ProjectColumn, Project
from ..models.release import Release
from ..core.database import SessionLocal


class AutomationEngine:
    """Evaluates automation rules against events and executes actions."""

    OPERATORS = {
        "equals": lambda a, b: str(a).lower() == str(b).lower(),
        "not_equals": lambda a, b: str(a).lower() != str(b).lower(),
        "contains": lambda a, b: str(b).lower() in str(a).lower(),
        "starts_with": lambda a, b: str(a).lower().startswith(str(b).lower()),
        "ends_with": lambda a, b: str(a).lower().endswith(str(b).lower()),
        "in": lambda a, b: str(a).lower() in [str(x).lower() for x in (b if isinstance(b, list) else [b])],
        "not_in": lambda a, b: str(a).lower() not in [str(x).lower() for x in (b if isinstance(b, list) else [b])],
        "greater_than": lambda a, b: float(a) > float(b),
        "less_than": lambda a, b: float(a) < float(b),
        "is_empty": lambda a, b: not a,
        "is_not_empty": lambda a, b: bool(a),
        "matches_regex": lambda a, b: bool(re.match(b, str(a))),
    }

    def get_field_value(self, data: dict, field_path: str):
        """Extract a value from nested dict using dot notation, e.g. 'actor.username'."""
        parts = field_path.split(".")
        current = data
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            elif isinstance(current, list) and part.isdigit():
                current = current[int(part)] if int(part) < len(current) else None
            else:
                return None
            if current is None:
                return None
        return current

    def evaluate_condition(self, condition: dict, event_data: dict) -> bool:
        """Evaluate a single condition against event data."""
        field = condition.get("field", "")
        operator = condition.get("op", "equals")
        expected = condition.get("value")

        actual = self.get_field_value(event_data, field)

        op_fn = self.OPERATORS.get(operator)
        if not op_fn:
            return False

        try:
            return op_fn(actual, expected)
        except (ValueError, TypeError):
            return False

    def evaluate_conditions(self, rule: AutomationRule, event_data: dict) -> tuple:
        """Evaluate all conditions for a rule.

        Returns:
            Tuple of (matched: bool, details: list of condition results)
        """
        conditions = rule.conditions or []
        if not conditions:
            return True, []

        results = []
        for cond in conditions:
            matched = self.evaluate_condition(cond, event_data)
            results.append({**cond, "matched": matched})

        if rule.condition_match == "any":
            overall = any(r["matched"] for r in results)
        else:  # "all"
            overall = all(r["matched"] for r in results)

        return overall, results

    def execute_action(self, action: dict, event_data: dict, db: Session) -> dict:
        """Execute a single action. Returns result dict."""
        action_type = action.get("type", "")
        params = action.get("params", {})

        # Template variable substitution in string params
        resolved_params = {}
        for key, value in params.items():
            if isinstance(value, str) and "{{" in value:
                resolved_params[key] = self._resolve_template(value, event_data)
            else:
                resolved_params[key] = value

        try:
            if action_type == "change_issue_state":
                return self._action_change_issue_state(resolved_params, event_data, db)
            elif action_type == "add_label":
                return self._action_add_label(resolved_params, event_data, db)
            elif action_type == "remove_label":
                return self._action_remove_label(resolved_params, event_data, db)
            elif action_type == "assign_user":
                return self._action_assign_user(resolved_params, event_data, db)
            elif action_type == "set_priority":
                return self._action_set_priority(resolved_params, event_data, db)
            elif action_type == "move_card":
                return self._action_move_card(resolved_params, event_data, db)
            elif action_type == "create_comment":
                return self._action_create_comment(resolved_params, event_data, db)
            elif action_type == "set_milestone":
                return self._action_set_milestone(resolved_params, event_data, db)
            elif action_type == "set_release":
                return self._action_set_release(resolved_params, event_data, db)
            elif action_type == "notify":
                return {"status": "sent", "message": f"Notification: {resolved_params}"}
            elif action_type == "send_release_notes":
                return self._action_send_release_notes(resolved_params, event_data, db)
            elif action_type == "run_agent":
                return self._action_run_agent(resolved_params, event_data, db)
            elif action_type == "webhook":
                return {"status": "skipped", "message": "Webhook execution not implemented yet"}
            else:
                return {"status": "unknown_action", "type": action_type}
        except Exception as e:
            return {"status": "error", "error": str(e)}

    def _resolve_template(self, template: str, data: dict) -> str:
        """Replace {{field.path}} placeholders with actual values from event data."""
        def replacer(match):
            path = match.group(1).strip()
            value = self.get_field_value(data, path)
            return str(value) if value is not None else ""
        return re.sub(r"\{\{(.+?)\}\}", replacer, template)

    def _resolve_issue(self, event_data, db):
        """Resolve the Issue referenced by the event payload, or None."""
        issue_id = (event_data.get("issue") or {}).get("id")
        if not issue_id:
            return None
        return db.query(Issue).filter(Issue.id == issue_id).first()

    def _resolve_repo_id(self, event_data, issue=None):
        """Resolve the repository id from the event or the issue."""
        repo_id = (event_data.get("repository") or {}).get("id") or event_data.get("repository_id")
        if not repo_id and issue is not None:
            repo_id = issue.repository_id
        return repo_id

    def _action_run_agent(self, params: dict, event_data: dict, db) -> dict:
        """Run a workspace command — and so the agent bound to it — with this event as its input
        (agent-readiness M4.2). ``params.command`` is the command slug; ``params.input`` is optional
        extra input. An event caused by that command's own agent never re-runs it (loop guard)."""
        from ..models.command import Command
        from . import command_dispatch
        slug = (params.get("command") or "").strip()
        if not slug:
            return {"status": "error", "error": "run_agent needs a command"}
        ws_id = command_dispatch._resolve_workspace_id(db, event_data or {})
        if ws_id is None:
            return {"status": "skipped", "message": "event has no workspace"}
        cmd = (db.query(Command).filter(Command.workspace_id == ws_id, Command.slug == slug,
                                        Command.enabled.is_(True)).first())
        if cmd is None:
            return {"status": "error", "error": f"no enabled command '{slug}' in this workspace"}
        if command_dispatch.is_self_trigger(cmd, event_data):
            return {"status": "skipped", "message": "event came from this command's own agent"}
        inv = command_dispatch.create_invocation(
            db, cmd, {"event": (event_data or {}).get("event_type") or "automation", "data": event_data,
                      "input": params.get("input")}, invoked_by_id=None)
        return {"status": "queued", "invocation_id": str(inv.id), "command": slug}

    def _action_change_issue_state(self, params, event_data, db):
        issue_id = event_data.get("issue", {}).get("id")
        new_state = params.get("state", "closed")
        if not issue_id:
            return {"status": "skipped", "reason": "No issue in event context"}
        issue = db.query(Issue).filter(Issue.id == issue_id).first()
        if not issue:
            return {"status": "skipped", "reason": "No issue in event context"}

        # Spec close gate: an automation rule must not close spec-linked work past the
        # AC-at-close gate that guards the REST/bead close paths. Apply the same gate
        # before a close transition; on a block, refuse the close and report it rather
        # than silently force-closing with unmet acceptance criteria.
        from .gate_checker import gate_checker

        cur = issue.state.value if hasattr(issue.state, "value") else str(issue.state)
        closing = new_state in gate_checker.CLOSE_STATES and cur not in gate_checker.CLOSE_STATES
        if closing:
            gate = gate_checker.check_transition(issue, new_state, db)
            if not gate["allowed"]:
                return {
                    "status": "blocked", "issue_id": str(issue_id),
                    "reason": "linked spec acceptance criteria not satisfied",
                    "blockers": gate["blockers"],
                }

        issue.state = new_state
        db.flush()
        if closing:
            gate_checker.advance_specs_to_done(issue, db)
        return {"status": "success", "issue_id": str(issue_id), "new_state": new_state}

    def _action_add_label(self, params, event_data, db):
        label_name = params.get("label")
        issue = self._resolve_issue(event_data, db)
        if not issue:
            return {"status": "failure", "reason": "No issue in event context"}
        if not label_name:
            return {"status": "failure", "reason": "No label specified"}
        label = db.query(Label).filter(
            Label.repository_id == issue.repository_id,
            func.lower(Label.name) == str(label_name).lower(),
        ).first()
        if not label:
            return {"status": "failure", "reason": f"Label '{label_name}' not found"}
        if label not in issue.labels:
            issue.labels.append(label)
            db.flush()
        return {"status": "success", "issue_id": str(issue.id), "label": label.name}

    def _action_remove_label(self, params, event_data, db):
        label_name = params.get("label")
        issue = self._resolve_issue(event_data, db)
        if not issue:
            return {"status": "failure", "reason": "No issue in event context"}
        if not label_name:
            return {"status": "failure", "reason": "No label specified"}
        target = next(
            (l for l in issue.labels if l.name.lower() == str(label_name).lower()),
            None,
        )
        if target is None:
            return {"status": "failure", "reason": f"Label '{label_name}' not on issue"}
        issue.labels.remove(target)
        db.flush()
        return {"status": "success", "issue_id": str(issue.id), "label": label_name}

    def _action_assign_user(self, params, event_data, db):
        username = params.get("username")
        issue = self._resolve_issue(event_data, db)
        if not issue:
            return {"status": "failure", "reason": "No issue in event context"}
        if not username:
            return {"status": "failure", "reason": "No username specified"}
        user = db.query(User).filter(func.lower(User.username) == str(username).lower()).first()
        if not user:
            return {"status": "failure", "reason": f"User '{username}' not found"}
        if user not in issue.assignees:
            # One person per issue: the rule's person replaces any other (who stays subscribed).
            from .issue_assignee import assign_person
            assign_person(db, issue, user)
            db.flush()
        return {"status": "success", "issue_id": str(issue.id), "username": user.username}

    def _action_set_priority(self, params, event_data, db):
        issue_id = event_data.get("issue", {}).get("id")
        if issue_id:
            issue = db.query(Issue).filter(Issue.id == issue_id).first()
            if issue:
                issue.priority = params.get("priority", "normal")
                db.flush()
                return {"status": "success", "priority": params.get("priority")}
        return {"status": "skipped", "reason": "No issue in event context"}

    def _action_move_card(self, params, event_data, db):
        to_column = params.get("to_column")
        if not to_column:
            return {"status": "failure", "reason": "No to_column specified"}

        # Resolve the card: prefer card.id from the event, else fall back to the
        # project card linked to the event's issue.
        card = None
        card_id = (event_data.get("card") or {}).get("id")
        if card_id:
            card = db.query(ProjectCard).filter(ProjectCard.id == card_id).first()
        if card is None:
            issue = self._resolve_issue(event_data, db)
            if issue:
                card = db.query(ProjectCard).filter(ProjectCard.issue_id == issue.id).first()
        if card is None:
            return {"status": "failure", "reason": "No card in event context"}

        # Find the current project for this card, then the target column by name.
        current_column = db.query(ProjectColumn).filter(
            ProjectColumn.id == card.column_id
        ).first()
        if current_column is None:
            return {"status": "failure", "reason": "Card column not found"}

        target = db.query(ProjectColumn).filter(
            ProjectColumn.project_id == current_column.project_id,
            func.lower(ProjectColumn.name) == str(to_column).lower(),
        ).first()
        if target is None:
            return {"status": "failure", "reason": f"Column '{to_column}' not found"}

        card.column_id = target.id
        db.flush()
        return {"status": "success", "card_id": str(card.id), "to_column": target.name}

    def _action_create_comment(self, params, event_data, db):
        body = params.get("body", "")
        if not body:
            return {"status": "failure", "reason": "No comment body specified"}
        issue = self._resolve_issue(event_data, db)
        if not issue:
            return {"status": "failure", "reason": "No issue in event context"}

        # Author the comment as the event actor if present; otherwise the issue author.
        author_id = (event_data.get("actor") or {}).get("id") or issue.author_id
        comment = Comment(issue_id=issue.id, author_id=author_id, body=body)
        db.add(comment)
        db.flush()
        return {"status": "success", "issue_id": str(issue.id), "comment_id": str(comment.id)}

    def _action_set_milestone(self, params, event_data, db):
        milestone_ref = params.get("milestone")
        issue = self._resolve_issue(event_data, db)
        if not issue:
            return {"status": "failure", "reason": "No issue in event context"}
        if not milestone_ref:
            return {"status": "failure", "reason": "No milestone specified"}
        # Resolve by id first, then by title within the repository.
        milestone = db.query(Milestone).filter(Milestone.id == milestone_ref).first() \
            if self._looks_like_uuid(milestone_ref) else None
        if milestone is None:
            milestone = db.query(Milestone).filter(
                Milestone.repository_id == issue.repository_id,
                func.lower(Milestone.title) == str(milestone_ref).lower(),
            ).first()
        if milestone is None:
            return {"status": "failure", "reason": f"Milestone '{milestone_ref}' not found"}
        issue.milestone_id = milestone.id
        db.flush()
        return {"status": "success", "issue_id": str(issue.id), "milestone_id": str(milestone.id)}

    def _action_set_release(self, params, event_data, db):
        release_ref = params.get("release")
        issue = self._resolve_issue(event_data, db)
        if not issue:
            return {"status": "failure", "reason": "No issue in event context"}
        if not release_ref:
            return {"status": "failure", "reason": "No release specified"}
        release = db.query(Release).filter(Release.id == release_ref).first() \
            if self._looks_like_uuid(release_ref) else None
        if release is None:
            release = db.query(Release).filter(
                Release.repository_id == issue.repository_id,
                func.lower(Release.name) == str(release_ref).lower(),
            ).first()
        if release is None:
            return {"status": "failure", "reason": f"Release '{release_ref}' not found"}
        issue.release_id = release.id
        db.flush()
        return {"status": "success", "issue_id": str(issue.id), "release_id": str(release.id)}

    @staticmethod
    def _looks_like_uuid(value) -> bool:
        try:
            import uuid as _uuid
            _uuid.UUID(str(value))
            return True
        except (ValueError, AttributeError, TypeError):
            return False

    def _action_send_release_notes(self, params, event_data, db):
        """Generate release notes for the shipped release and post them to Slack (atlas #252).

        Release-scoped, not issue-scoped: resolves the Release from the event payload
        ({"release": {"id": ...}}), builds the deterministic changelog, and posts it to the
        workspace/env Slack webhook (best-effort, sync). Notes are always generated even if no
        channel is configured, so the action never hard-fails a rule."""
        from . import release_rollup
        from ..models.repository import Repository

        rel = (event_data or {}).get("release") or {}
        release = db.query(Release).filter(Release.id == rel.get("id")).first() if rel.get("id") else None
        if release is None:
            return {"status": "error", "error": "release not found in event payload"}

        rollup = release_rollup.build_rollup(db, release)
        notes = release_rollup.render_release_notes_markdown(rollup)

        # Slack target: explicit param → workspace config → platform env. Best-effort.
        webhook = params.get("webhook_url") or ""
        channel = params.get("channel") or None
        if not webhook:
            repo = db.query(Repository).filter(Repository.id == release.repository_id).first()
            ws = None
            if repo is not None and getattr(repo, "workspace_id", None):
                from ..models.workspace import Workspace
                ws = db.query(Workspace).filter(Workspace.id == repo.workspace_id).first()
            webhook = (getattr(ws, "slack_webhook_url", None) if ws else None) or os.environ.get("SLACK_WEBHOOK_URL", "")
            if channel is None and ws is not None:
                channel = getattr(ws, "slack_channel", None)

        sent = False
        if webhook:
            try:
                import httpx
                payload = {"text": f":rocket: *Release notes — {release.name}*\n{notes}"}
                if channel:
                    payload["channel"] = channel
                with httpx.Client(timeout=10.0) as client:
                    resp = client.post(webhook, json=payload)
                sent = resp.status_code < 400
            except Exception as e:  # never fail the rule over a delivery hiccup
                return {"status": "generated_send_failed", "release": release.name,
                        "chars": len(notes), "error": str(e)}

        return {
            "status": "sent" if sent else "generated_no_channel",
            "release": release.name,
            "chars": len(notes),
            "preview": notes[:500],
        }

    async def process_event(self, event_type: str, event_data: dict):
        """Process an event against all matching automation rules."""
        db = SessionLocal()
        try:
            # Get repository_id from event data
            repo_id = event_data.get("repository", {}).get("id") or event_data.get("repository_id")
            if not repo_id:
                return

            # Find all enabled rules matching this event type
            rules = db.query(AutomationRule).filter(
                AutomationRule.repository_id == repo_id,
                AutomationRule.enabled == True,
                AutomationRule.trigger_event == event_type
            ).all()

            for rule in rules:
                # Evaluate conditions
                matched, condition_details = self.evaluate_conditions(rule, event_data)

                # Execute actions if conditions match
                action_results = []
                if matched:
                    for action in (rule.actions or []):
                        result = self.execute_action(action, event_data, db)
                        action_results.append({**action, "result": result})

                # Log execution
                execution = AutomationExecution(
                    rule_id=rule.id,
                    trigger_event=event_type,
                    event_data=event_data,
                    conditions_matched=matched,
                    actions_executed=action_results,
                    success=matched and all(
                        r.get("result", {}).get("status") != "error" for r in action_results
                    ),
                    error_message=None
                )
                db.add(execution)

                # Update rule stats
                rule.execution_count = (rule.execution_count or 0) + 1
                rule.last_executed_at = func.now()

            db.commit()
        except Exception as e:
            db.rollback()
            print(f"Automation engine error: {e}")
        finally:
            db.close()


# Global singleton instance
engine = AutomationEngine()
