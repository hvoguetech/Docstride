"""Tech Stack Profile — fragment algebra, resolution, palette, and off-palette
validation (Phase 2, bead s25.3)."""

from app.models.workspace import Workspace
from app.services import tech_stack as ts
from app.services import architecture_structure as arch


def _frag(providers=None, capabilities=None):
    return {"providers": providers or {}, "capabilities": capabilities or {}}


WS = _frag(
    providers={
        "aws": {"services": ["S3", "SQS", "RDS"]},
        "railway": {"services": ["Postgres", "Redis"]},
    },
    capabilities={
        "queue": ["aws:SQS"],
        "cache": ["railway:Redis"],
        "relational_db": ["railway:Postgres", "aws:RDS"],
    },
)


# ── Pure algebra ─────────────────────────────────────────────────────────────

def test_merge_unions_services_and_dedups():
    m = ts.merge_fragment(
        _frag(providers={"aws": {"services": ["S3", "SQS"]}}),
        _frag(providers={"aws": {"services": ["SQS", "RDS"]}, "gcp": {"services": ["Pub/Sub"]}}),
    )
    assert m["providers"]["aws"]["services"] == ["S3", "SQS", "RDS"]
    assert m["providers"]["gcp"]["services"] == ["Pub/Sub"]


def test_merge_unions_capabilities():
    m = ts.merge_fragment(
        _frag(capabilities={"queue": ["aws:SQS"]}),
        _frag(capabilities={"queue": ["gcp:Pub/Sub"], "cache": ["railway:Redis"]}),
    )
    assert m["capabilities"]["queue"] == ["aws:SQS", "gcp:Pub/Sub"]
    assert m["capabilities"]["cache"] == ["railway:Redis"]


def test_subtract_removes_service_and_drops_empty_provider():
    base = _frag(providers={"aws": {"services": ["S3"]}, "railway": {"services": ["Postgres", "Redis"]}})
    out = ts.subtract_fragment(base, _frag(providers={"aws": {"services": ["S3"]},
                                                      "railway": {"services": ["Redis"]}}))
    assert "aws" not in out["providers"]  # all services removed → provider dropped
    assert out["providers"]["railway"]["services"] == ["Postgres"]


def test_subtract_full_provider_exclusion():
    base = _frag(providers={"aws": {"services": ["S3", "SQS"]}})
    # exclude aws with no services listed → drop the whole provider
    out = ts.subtract_fragment(base, _frag(providers={"aws": {"services": []}}))
    assert "aws" not in out["providers"]


def test_subtract_capability_entry():
    base = _frag(capabilities={"queue": ["aws:SQS", "gcp:Pub/Sub"]})
    out = ts.subtract_fragment(base, _frag(capabilities={"queue": ["aws:SQS"]}))
    assert out["capabilities"]["queue"] == ["gcp:Pub/Sub"]


def test_resolve_workspace_plus_add_minus_exclude():
    override = {
        "add": _frag(providers={"gcp": {"services": ["Pub/Sub"]}},
                     capabilities={"queue": ["gcp:Pub/Sub"]}),
        "exclude": _frag(capabilities={"queue": ["aws:SQS"]}),
    }
    resolved = ts.resolve_fragment(WS, override)
    assert resolved["providers"]["gcp"]["services"] == ["Pub/Sub"]
    assert resolved["capabilities"]["queue"] == ["gcp:Pub/Sub"]  # aws:SQS excluded, gcp added


def test_resolve_handles_none():
    assert ts.resolve_fragment(None, None) == ts.empty_fragment()


def test_resolve_prunes_capability_when_provider_service_excluded():
    # cache→railway:Redis is dangling once Redis is excluded from providers.
    resolved = ts.resolve_fragment(WS, {"exclude": _frag(providers={"railway": {"services": ["Redis"]}})})
    assert "cache" not in resolved["capabilities"]
    assert "railway:Redis" not in ts.palette(resolved)


# ── Palette + options ────────────────────────────────────────────────────────

def test_palette_flattens_providers_and_capabilities():
    p = ts.palette(WS)
    assert "aws:S3" in p and "aws:SQS" in p and "railway:Redis" in p and "railway:Postgres" in p


def test_capability_options():
    assert ts.capability_options(WS, "relational_db") == ["railway:Postgres", "aws:RDS"]
    assert ts.capability_options(WS, "search") == []


# ── catalog-driven capability derivation (s25.8) ─────────────────────────────

def test_derive_capabilities_from_catalog():
    frag = _frag(providers={"aws": {"services": ["S3", "SQS"]},
                            "railway": {"services": ["Postgres", "Redis"]}})
    caps = ts.derive_capabilities(frag)
    assert caps["object_storage"] == ["aws:S3"]
    assert caps["queue"] == ["aws:SQS", "railway:Redis"]   # Redis maps to cache+queue
    assert caps["relational_db"] == ["railway:Postgres"]
    assert "aws:S3" not in caps.get("queue", [])


def test_derive_ignores_unknown_services():
    frag = _frag(providers={"aws": {"services": ["MysteryService"]}})
    assert ts.derive_capabilities(frag) == {}


def test_with_derived_capabilities_replaces_map():
    frag = _frag(providers={"aws": {"services": ["SQS"]}},
                 capabilities={"queue": ["bogus:thing"]})  # client-sent junk
    out = ts.with_derived_capabilities(frag)
    assert out["capabilities"] == {"queue": ["aws:SQS"]}   # replaced by catalog-derived


# ── DB accessors + resolution ────────────────────────────────────────────────

def test_workspace_profile_upsert_and_get(db, support_ws):
    ts.upsert_workspace_profile(db, support_ws.id, WS)
    row = ts.get_workspace_profile(db, support_ws.id)
    assert row is not None and row.data["providers"]["aws"]["services"] == ["S3", "SQS", "RDS"]
    # upsert overwrites in place (no duplicate row)
    ts.upsert_workspace_profile(db, support_ws.id, _frag(providers={"aws": {"services": ["S3"]}}))
    row2 = ts.get_workspace_profile(db, support_ws.id)
    assert row2.id == row.id and row2.data["providers"]["aws"]["services"] == ["S3"]


def test_resolve_for_repository_applies_override(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    ts.upsert_workspace_profile(db, support_ws.id, WS)
    ts.upsert_repo_override(db, repo.id, {
        "add": _frag(providers={"aws": {"services": ["OpenSearch"]}},
                     capabilities={"search": ["aws:OpenSearch"]}),
        "exclude": _frag(providers={"railway": {"services": ["Redis"]}}),
    })
    resolved = ts.resolve_for_repository(db, repo)
    assert resolved["capabilities"]["search"] == ["aws:OpenSearch"]        # repo add
    assert "railway:Redis" not in ts.palette(resolved)                      # repo exclude (pruned everywhere)
    assert "aws:SQS" in ts.palette(resolved)                                # workspace default


def test_resolve_for_repository_no_profile_is_empty(db, repo):
    assert ts.resolve_for_repository(db, repo) == ts.empty_fragment()


# ── Off-palette validation (architecture_structure integration) ──────────────

def _artifact_with_cache(store):
    return {
        "components": [{"id": "api", "name": "API", "responsibility": "r"}],
        "caches": [{"name": "c", "store": store, "invalidate_on": "x"}],
    }


def test_off_palette_store_is_warning():
    r = arch.validate(_artifact_with_cache("aws:DynamoDB"), palette=ts.palette(WS))
    assert r.ok  # warning, not error
    assert any(i.code == "off_palette" and i.ref == "aws:DynamoDB" for i in r.warnings)


def test_on_palette_store_is_clean():
    r = arch.validate(_artifact_with_cache("railway:Redis"), palette=ts.palette(WS))
    assert not any(i.code == "off_palette" for i in r.warnings)


def test_no_palette_means_no_off_palette_check():
    r = arch.validate(_artifact_with_cache("aws:DynamoDB"))  # palette omitted
    assert not any(i.code == "off_palette" for i in r.issues)
