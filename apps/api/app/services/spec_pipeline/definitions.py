"""Spec pipeline definitions — phases-as-data (atlas #425; workflow binding in #426).

A pipeline is an ordered list of stage entries. An entry is a bare stage ``key``, or a
``{"key": ..., "config": {...}}`` dict to pass per-stage configuration (the config reaches the
stage via ``ctx.stage_config``). ``atlas-default`` lists the legacy ``SpecWriterEngine.execute()``
order exactly, so running it is behavior-identical.

Workflow-bound resolution (``resolve_active_pipeline`` off ``workflows.py``'s ``spec_pipeline``
key) and alternative pipelines (``interleaved-verified``, ``speckit-split``) land in #426 / #428.
"""
from __future__ import annotations

from typing import Iterator, Optional

# The legacy order, extracted 1:1 from SpecWriterEngine.execute() (spec_writer.py). ``ask_first``
# reflects the #401 pre-draft gate now in the legacy body, so atlas-default stays behavior-identical.
ATLAS_DEFAULT_STAGES = [
    "resolve_inputs",
    "resolve_rubric",
    "resolve_template",
    "compose_prompt",
    "ask_first",
    "generate",
    "lint_repair",
    "extract_questions",
    "persist",
    "structure",
    "finalize",
]

# Interleaved + verified (#428): FR+AC interleaved in the draft, nested per-subsection AC rows, and a
# global AC-coverage/EARS critic (with repair) after structuring. Same base stages as atlas-default.
INTERLEAVED_VERIFIED_STAGES = [
    "resolve_inputs",
    "resolve_rubric",
    "resolve_template",
    {"key": "compose_prompt", "config": {"interleave_acs": True}},
    "ask_first",
    "generate",
    "lint_repair",
    "extract_questions",
    "persist",
    {"key": "structure", "config": {"nested": True}},
    {"key": "ac_critic", "config": {"repair": True, "nested": True}},
    "finalize",
]

SPEC_PIPELINES: dict[str, dict] = {
    "atlas-default": {
        "slug": "atlas-default",
        "name": "Atlas (default)",
        "stages": list(ATLAS_DEFAULT_STAGES),
    },
    "interleaved-verified": {
        "slug": "interleaved-verified",
        "name": "Interleaved + verified",
        "stages": list(INTERLEAVED_VERIFIED_STAGES),
    },
}

DEFAULT_PIPELINE = "atlas-default"


def get_pipeline(slug: Optional[str] = None) -> dict:
    """The pipeline for ``slug``, or ``atlas-default`` for unknown/empty (guarded like
    ``workflows.get_workflow``)."""
    return SPEC_PIPELINES.get((slug or "").strip(), SPEC_PIPELINES[DEFAULT_PIPELINE])


def iter_stages(definition: dict) -> Iterator[tuple[str, dict]]:
    """Yield ``(key, config)`` for each stage entry, normalizing the bare-string and
    ``{key, config}`` forms. Entries without a key are skipped."""
    for entry in (definition or {}).get("stages", []) or []:
        if isinstance(entry, str) and entry:
            yield entry, {}
        elif isinstance(entry, dict) and entry.get("key"):
            yield entry["key"], (entry.get("config") or {})


def describe_pipeline(definition: dict) -> dict:
    """A pipeline for the API/UI (atlas #427): slug, name, and stages expanded to ``[{key, config}]``."""
    return {
        "slug": definition.get("slug"),
        "name": definition.get("name"),
        "stages": [{"key": k, "config": cfg} for k, cfg in iter_stages(definition)],
    }


def all_pipelines() -> list[dict]:
    """Every built-in pipeline, described — the list a pipeline picker/editor renders (atlas #427)."""
    return [describe_pipeline(p) for p in SPEC_PIPELINES.values()]


def stages_from_graph(graph: dict) -> list[dict]:
    """Ordered ``[{key, config}]`` from a React Flow ``{nodes, edges}`` graph (atlas #436).

    Nodes carry ``data.stageKey`` (+ optional ``data.config``); edges define order. Walks the linear
    chain from the node(s) with no incoming edge, following one out-edge per node, then appends any
    disconnected nodes in insertion order. Nodes whose ``stageKey`` isn't a registered stage are
    dropped, so a malformed graph degrades gracefully rather than crashing a run."""
    from app.services.spec_pipeline.stage import available
    nodes = {n["id"]: n for n in (graph or {}).get("nodes", []) or []
             if isinstance(n, dict) and n.get("id")}
    edges = [(e.get("source"), e.get("target")) for e in (graph or {}).get("edges", []) or []
             if isinstance(e, dict) and e.get("source") and e.get("target")]
    known = set(available())
    incoming = {t for _, t in edges}
    nxt: dict = {}
    for s, t in edges:
        nxt.setdefault(s, t)  # linear: first out-edge wins
    starts = [nid for nid in nodes if nid not in incoming] or list(nodes)
    ordered, seen = [], set()
    for start in starts:
        cur = start
        while cur in nodes and cur not in seen:
            seen.add(cur)
            ordered.append(cur)
            cur = nxt.get(cur)
    for nid in nodes:  # disconnected leftovers, in insertion order
        if nid not in seen:
            ordered.append(nid)
    out = []
    for nid in ordered:
        data = nodes[nid].get("data") or {}
        key = data.get("stageKey") or data.get("key")
        if key in known:
            out.append({"key": key, "config": data.get("config") or {}})
    return out


def graph_from_builtin(slug: str) -> dict:
    """A React Flow ``{nodes, edges}`` graph laid out as a linear chain of a built-in pipeline's
    stages — the starting point when a workspace clones a built-in to edit (atlas #436)."""
    definition = get_pipeline(slug)
    nodes, edges, prev = [], [], None
    for i, (key, config) in enumerate(iter_stages(definition)):
        nid = f"n{i}"
        nodes.append({
            "id": nid, "type": "stage",
            "position": {"x": 80 + (i % 4) * 220, "y": 80 + (i // 4) * 140},
            "data": {"stageKey": key, "config": config},
        })
        if prev is not None:
            edges.append({"id": f"e{i}", "source": prev, "target": nid})
        prev = nid
    return {"nodes": nodes, "edges": edges}
