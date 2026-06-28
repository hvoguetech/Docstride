"""Validate ticket custom_fields against a customer's field catalog.

The catalog (SupportCustomFieldDef) is the source of truth: unknown keys are
rejected, types coerced/checked, select values must be in options, required fields
enforced. Keeps the JSONB values typed + meaningful (vs. free-form labels).
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from ..models.support import SupportCustomFieldDef


class CustomFieldError(ValueError):
    """Raised when submitted custom_fields don't satisfy the catalog."""


def _coerce(value, field_type: str, key: str):
    if value is None:
        return None
    if field_type == "number":
        try:
            return float(value)
        except (TypeError, ValueError):
            raise CustomFieldError(f"field {key!r} must be a number")
    if field_type == "bool":
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("true", "1", "yes"):
            return True
        if str(value).lower() in ("false", "0", "no"):
            return False
        raise CustomFieldError(f"field {key!r} must be a boolean")
    # text / select / date → store as string
    return str(value)


def validate_custom_fields(
    db: Session, customer_id, values: Optional[dict], *, require_all: bool = False
) -> dict:
    """Validate + coerce ``values`` against the customer's catalog. Returns the cleaned
    dict. ``require_all`` enforces required fields (use on final submit, not partial edits)."""
    values = values or {}
    defs = {
        d.key: d
        for d in db.query(SupportCustomFieldDef)
        .filter(SupportCustomFieldDef.customer_id == customer_id)
        .all()
    }

    unknown = [k for k in values if k not in defs]
    if unknown:
        raise CustomFieldError(f"unknown custom field(s): {unknown}")

    cleaned: dict = {}
    for key, raw in values.items():
        d = defs[key]
        coerced = _coerce(raw, d.field_type, key)
        if d.field_type == "select" and coerced is not None:
            allowed = d.options or []
            if coerced not in allowed:
                raise CustomFieldError(f"field {key!r} must be one of {allowed}")
        cleaned[key] = coerced

    if require_all:
        missing = [k for k, d in defs.items() if d.required and not values.get(k)]
        if missing:
            raise CustomFieldError(f"missing required custom field(s): {missing}")

    return cleaned
