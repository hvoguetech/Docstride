"""Glossary-grounded generation helper (atlas #687): relevance filter, scope rule, aliases, binding,
and the config off-switch. Unit-level — drives services.glossary_grounding.build_block directly."""

import pytest

from app.models.term_definition import TermDefinition
from app.models.term_alias import TermAlias
from app.models.graph_quality_config import GraphQualityConfig
from app.services import glossary_grounding as gg


@pytest.fixture()
def ws(support_ws):
    return support_ws


def _def(db, ws, label, definition, status="verified"):
    d = TermDefinition(workspace_id=ws.id, term_id=f"ws_{ws.id}:term:{label.lower().replace(' ', '-')}",
                       label=label, definition=definition, status=status)
    db.add(d); db.flush()
    return d


def _cfg(db, ws, **knobs):
    row = db.query(GraphQualityConfig).filter(GraphQualityConfig.workspace_id == ws.id).first()
    if row is None:
        row = GraphQualityConfig(workspace_id=ws.id); db.add(row)
    for k, v in knobs.items():
        setattr(row, k, v)
    db.flush()
    return row


def test_relevant_only_injects_terms_in_scope(db, ws):
    _def(db, ws, "Order Management System", "The system that manages orders.")
    _def(db, ws, "Shipping Provider", "A carrier that ships orders.")
    # scope mentions only the first term
    block = gg.build_block(db, workspace_id=ws.id, scope_text="We need the Order Management System to expose an API.")
    assert "Order Management System" in block
    assert "Shipping Provider" not in block          # not relevant → not injected


def test_off_injects_nothing(db, ws):
    _def(db, ws, "Order Management System", "…")
    _cfg(db, ws, glossary_grounding="off")
    assert gg.build_block(db, workspace_id=ws.id, scope_text="the Order Management System") == ""


def test_all_mode_ignores_relevance(db, ws):
    _def(db, ws, "Fulfillment", "Getting the order to the customer.")
    _cfg(db, ws, glossary_grounding="all")
    block = gg.build_block(db, workspace_id=ws.id, scope_text="totally unrelated text")
    assert "Fulfillment" in block                    # 'all' → injected regardless of scope


def test_scope_verified_only(db, ws):
    _def(db, ws, "Payment Gateway", "verified def", status="verified")
    _def(db, ws, "Refund Window", "suggested def", status="suggested")
    _cfg(db, ws, glossary_scope="verified_only", glossary_grounding="all")
    block = gg.build_block(db, workspace_id=ws.id, scope_text="x")
    assert "Payment Gateway" in block and "Refund Window" not in block


def test_scope_verified_else_all_falls_back(db, ws):
    _def(db, ws, "Refund Window", "suggested def", status="suggested")   # none verified
    _cfg(db, ws, glossary_scope="verified_else_all", glossary_grounding="all")
    block = gg.build_block(db, workspace_id=ws.id, scope_text="x")
    assert "Refund Window" in block                  # no verified → falls back to all


def test_aliases_injected_when_form_in_scope(db, ws):
    _def(db, ws, "Order Management System", "…")
    db.add(TermAlias(workspace_id=ws.id, alias_term_id="a", canonical_term_id="c",
                     alias_label="OMS", canonical_label="Order Management System")); db.flush()
    block = gg.build_block(db, workspace_id=ws.id, scope_text="the OMS handles orders")
    assert 'use **Order Management System** (not "OMS")' in block


def test_hard_vs_soft_binding(db, ws):
    _def(db, ws, "Order Management System", "…")
    _cfg(db, ws, glossary_binding="hard")
    assert "MUST use these terms" in gg.build_block(db, workspace_id=ws.id, scope_text="Order Management System")
    _cfg(db, ws, glossary_binding="soft")
    assert "prefer these terms" in gg.build_block(db, workspace_id=ws.id, scope_text="Order Management System").lower()


def test_no_workspace_returns_empty(db):
    assert gg.build_block(db, workspace_id=None, scope_text="anything") == ""
