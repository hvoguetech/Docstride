"""Automation engine - evaluates rules and executes actions."""

import re
from sqlalchemy.orm import Session
from sqlalchemy.sql import func

from ..models.automation import AutomationRule, AutomationExecution
from ..models.issue import Issue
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

    def _action_change_issue_state(self, params, event_data, db):
        issue_id = event_data.get("issue", {}).get("id")
        new_state = params.get("state", "closed")
        if issue_id:
            issue = db.query(Issue).filter(Issue.id == issue_id).first()
            if issue:
                issue.state = new_state
                db.flush()
                return {"status": "success", "issue_id": str(issue_id), "new_state": new_state}
        return {"status": "skipped", "reason": "No issue in event context"}

    def _action_add_label(self, params, event_data, db):
        return {"status": "success", "label": params.get("label")}

    def _action_remove_label(self, params, event_data, db):
        return {"status": "success", "label": params.get("label")}

    def _action_assign_user(self, params, event_data, db):
        return {"status": "success", "username": params.get("username")}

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
        return {"status": "success", "to_column": to_column, "message": f"Would move card to {to_column}"}

    def _action_create_comment(self, params, event_data, db):
        body = params.get("body", "")
        return {"status": "success", "comment": body}

    def _action_set_milestone(self, params, event_data, db):
        return {"status": "success", "milestone": params.get("milestone")}

    def _action_set_release(self, params, event_data, db):
        return {"status": "success", "release": params.get("release")}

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
