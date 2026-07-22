"""Tech Stack Profile service — the palette the Architect picks from.

Resolution altitude (docs §6.2): a repository's effective palette is the
workspace default, plus the repo's additions, minus the repo's exclusions:

    resolved = workspace_fragment  ∪  repo.add  −  repo.exclude

A *fragment* is a plain dict:

    {
      "providers":    { "<prov>": {"services": ["S1", "S2"]} },
      "capabilities": { "<cap>":  ["prov:Svc", ...] }
    }

The pure merge/subtract/resolve functions carry no DB and are exhaustively
tested; the DB accessors are thin. `palette()` flattens a fragment into the set
of service identifiers ("prov:Svc") that palette-bound architecture fields
(architecture_structure) validate against.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..models.repository import Repository
from ..models.tech_stack import TechStackProfile

logger = logging.getLogger(__name__)

# Suggested capability vocabulary (docs open-question #6). NOT enforced — a
# workspace may use any capability key — but offered by the wizard for consistency
# and so the Architect can reason generically.
SUGGESTED_CAPABILITIES: tuple[str, ...] = (
    "queue", "pubsub", "cache", "relational_db", "document_db", "object_storage",
    "compute", "search", "cdn", "secrets", "observability",
)

# Built-in knowledge of common providers → their services → the capabilities each
# provides. Used to (a) pre-populate a provider's services in the wizard and (b)
# AUTO-DERIVE the capability map, so users never hand-map capabilities. Services not
# in the catalog simply carry no derived capability (a workspace can still list them).
PROVIDER_CATALOG: dict[str, dict[str, list[str]]] = {
    "aws": {
        "S3": ["object_storage"], "SQS": ["queue"], "SNS": ["pubsub"],
        "RDS": ["relational_db"], "Aurora": ["relational_db"], "DynamoDB": ["document_db"],
        "ElastiCache": ["cache"], "Lambda": ["compute"], "ECS": ["compute"], "EC2": ["compute"],
        "CloudFront": ["cdn"], "OpenSearch": ["search"], "Secrets Manager": ["secrets"],
        "CloudWatch": ["observability"],
    },
    "gcp": {
        "Cloud Storage": ["object_storage"], "Pub/Sub": ["queue", "pubsub"],
        "Cloud SQL": ["relational_db"], "Firestore": ["document_db"], "Memorystore": ["cache"],
        "Cloud Run": ["compute"], "GKE": ["compute"], "Cloud CDN": ["cdn"],
        "Secret Manager": ["secrets"], "Cloud Logging": ["observability"],
    },
    "azure": {
        "Blob Storage": ["object_storage"], "Service Bus": ["queue"], "Azure SQL": ["relational_db"],
        "Cosmos DB": ["document_db"], "Cache for Redis": ["cache"], "Functions": ["compute"],
        "AKS": ["compute"], "Front Door": ["cdn"], "Cognitive Search": ["search"],
        "Key Vault": ["secrets"], "Monitor": ["observability"],
    },
    "railway": {
        "Postgres": ["relational_db"], "Redis": ["cache", "queue"],
        "Buckets": ["object_storage"], "Service": ["compute"],
    },
    "vercel": {
        "Functions": ["compute"], "Edge Network": ["cdn"], "Postgres": ["relational_db"],
        "KV": ["cache"], "Blob": ["object_storage"],
    },
    "cloudflare": {
        "R2": ["object_storage"], "Workers": ["compute"], "KV": ["cache"],
        "D1": ["relational_db"], "Queues": ["queue"], "CDN": ["cdn"],
    },
    "supabase": {
        "Postgres": ["relational_db"], "Storage": ["object_storage"], "Realtime": ["pubsub"],
        "Edge Functions": ["compute"],
    },
    "fly": {
        "Machines": ["compute"], "Postgres": ["relational_db"], "Redis": ["cache"],
    },
}

# Popular APPLICATION stacks by category (distinct from cloud infra above). Offered in
# the wizard; a workspace may add its own. Stored on the profile as
# ``stacks: {category: [names]}`` and used by the Architect as framework/language context.
STACK_CATALOG: dict[str, list[str]] = {
    "backend": ["Java/Spring", "Node.js", "Python/FastAPI", "Python/Django", "Ruby on Rails",
                "Go", ".NET", "PHP/Laravel", "Elixir/Phoenix", "Rust/Axum"],
    "frontend": ["ReactJS", "Next.js", "Vue.js", "Nuxt", "Angular", "SvelteKit", "Remix", "Astro"],
    "mobile": ["React Native", "Flutter", "Swift/iOS", "Kotlin/Android", "Expo"],
    "middleware": ["Kafka", "RabbitMQ", "GraphQL", "gRPC", "REST", "Nginx", "Envoy", "Temporal"],
}
STACK_CATEGORIES: tuple[str, ...] = ("backend", "frontend", "mobile", "middleware")


# ── Pure fragment algebra ────────────────────────────────────────────────────

def empty_fragment() -> dict:
    return {"providers": {}, "capabilities": {}, "stacks": {}}


def _stacks(frag: Optional[dict]) -> dict:
    if not isinstance(frag, dict):
        return {}
    s = frag.get("stacks")
    return s if isinstance(s, dict) else {}


def _providers(frag: Optional[dict]) -> dict:
    if not isinstance(frag, dict):
        return {}
    p = frag.get("providers")
    return p if isinstance(p, dict) else {}


def _capabilities(frag: Optional[dict]) -> dict:
    if not isinstance(frag, dict):
        return {}
    c = frag.get("capabilities")
    return c if isinstance(c, dict) else {}


def _services_of(provider_entry) -> list[str]:
    if not isinstance(provider_entry, dict):
        return []
    svcs = provider_entry.get("services")
    return [s for s in svcs if isinstance(s, str) and s] if isinstance(svcs, list) else []


def _dedup(seq) -> list[str]:
    """Order-preserving de-dup."""
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def merge_fragment(base: Optional[dict], add: Optional[dict]) -> dict:
    """Union of two fragments: providers' services and capabilities' lists combine."""
    out = empty_fragment()
    bp, ap = _providers(base), _providers(add)
    for prov in _dedup(list(bp) + list(ap)):
        services = _dedup(_services_of(bp.get(prov)) + _services_of(ap.get(prov)))
        out["providers"][prov] = {"services": services}
    bc, ac = _capabilities(base), _capabilities(add)
    for cap in _dedup(list(bc) + list(ac)):
        vals = _dedup((bc.get(cap) or []) + (ac.get(cap) or []))
        out["capabilities"][cap] = [v for v in vals if isinstance(v, str) and v]
    bs, as_ = _stacks(base), _stacks(add)
    for cat in _dedup(list(bs) + list(as_)):
        names = _dedup((bs.get(cat) or []) + (as_.get(cat) or []))
        out["stacks"][cat] = [n for n in names if isinstance(n, str) and n]
    return out


def subtract_fragment(base: Optional[dict], exclude: Optional[dict]) -> dict:
    """Remove exclude's services/capability-entries from base.

    A provider with all services removed is dropped; a capability with an empty
    list is dropped.
    """
    out = empty_fragment()
    bp, ep = _providers(base), _providers(exclude)
    for prov, entry in bp.items():
        removed = set(_services_of(ep.get(prov)))
        services = [s for s in _services_of(entry) if s not in removed]
        # If the provider is listed in exclude with no services, drop it entirely.
        prov_fully_excluded = prov in ep and not _services_of(ep.get(prov))
        if services and not prov_fully_excluded:
            out["providers"][prov] = {"services": services}
    bc, ec = _capabilities(base), _capabilities(exclude)
    for cap, vals in bc.items():
        removed = set(ec.get(cap) or [])
        cap_fully_excluded = cap in ec and not (ec.get(cap) or [])
        kept = [v for v in (vals or []) if v not in removed]
        if kept and not cap_fully_excluded:
            out["capabilities"][cap] = kept
    bs, es = _stacks(base), _stacks(exclude)
    for cat, names in bs.items():
        removed = set(es.get(cat) or [])
        cat_fully_excluded = cat in es and not (es.get(cat) or [])
        kept = [n for n in (names or []) if n not in removed]
        if kept and not cat_fully_excluded:
            out["stacks"][cat] = kept
    return out


def _prune_dangling_capabilities(fragment: dict) -> dict:
    """Capabilities are a VIEW over providers: drop any "prov:Svc" capability value
    that no longer maps to a live provider service (e.g. after an exclude), so the
    resolved palette is always self-consistent. Empties are dropped."""
    live = {f"{prov}:{svc}" for prov, entry in _providers(fragment).items()
            for svc in _services_of(entry)}
    caps = {}
    for cap, vals in _capabilities(fragment).items():
        kept = [v for v in (vals or []) if v in live]
        if kept:
            caps[cap] = kept
    fragment["capabilities"] = caps
    return fragment


def resolve_fragment(workspace_fragment: Optional[dict], repo_override: Optional[dict]) -> dict:
    """workspace ∪ repo.add − repo.exclude. repo_override = {"add":.., "exclude":..}.

    Capability entries referencing an excluded/absent provider service are pruned
    so the resolved fragment is internally consistent.
    """
    base = merge_fragment(empty_fragment(), workspace_fragment)
    ov = repo_override if isinstance(repo_override, dict) else {}
    base = merge_fragment(base, ov.get("add"))
    base = subtract_fragment(base, ov.get("exclude"))
    return _prune_dangling_capabilities(base)


def palette(fragment: Optional[dict]) -> set[str]:
    """Flatten a resolved fragment to the set of "prov:Service" identifiers.

    Includes both provider→services (as "prov:Service") and any capability values
    (which are already "prov:Service" strings), so an off-palette check catches
    fields naming a service that isn't declared anywhere.
    """
    ids: set[str] = set()
    for prov, entry in _providers(fragment).items():
        for svc in _services_of(entry):
            ids.add(f"{prov}:{svc}")
    for _cap, vals in _capabilities(fragment).items():
        for v in (vals or []):
            if isinstance(v, str) and v:
                ids.add(v)
    return ids


def capability_options(fragment: Optional[dict], capability: str) -> list[str]:
    """Palette entries offered for a capability (e.g. 'queue' → ['aws:SQS', 'gcp:Pub/Sub'])."""
    vals = _capabilities(fragment).get(capability) or []
    return [v for v in vals if isinstance(v, str) and v]


def derive_capabilities(fragment: Optional[dict]) -> dict:
    """Auto-derive the capability map from a fragment's providers+services via
    PROVIDER_CATALOG — so the user never hand-maps capabilities. Returns
    {capability: ["prov:Svc", ...]} for every catalog-known service selected."""
    caps: dict = {}
    for prov, entry in _providers(fragment).items():
        catalog = PROVIDER_CATALOG.get(prov, {})
        for svc in _services_of(entry):
            for cap in catalog.get(svc, []):
                sid = f"{prov}:{svc}"
                caps.setdefault(cap, [])
                if sid not in caps[cap]:
                    caps[cap].append(sid)
    return caps


def with_derived_capabilities(fragment: Optional[dict]) -> dict:
    """A copy of the fragment with its ``capabilities`` replaced by the catalog-derived
    map. Used at save time so the stored profile's capabilities are always authoritative
    and consistent with the selected services (no manual mapping)."""
    providers = {p: {"services": _services_of(e)} for p, e in _providers(fragment).items()}
    stacks = {cat: [n for n in (names or []) if isinstance(n, str) and n]
              for cat, names in _stacks(fragment).items()}
    return {"providers": providers, "capabilities": derive_capabilities(fragment),
            "stacks": stacks}


# ── DB accessors (thin) ──────────────────────────────────────────────────────

def get_workspace_profile(db, workspace_id) -> Optional[TechStackProfile]:
    if workspace_id is None:
        return None
    return (db.query(TechStackProfile)
            .filter(TechStackProfile.workspace_id == workspace_id).first())


def get_repo_override(db, repository_id) -> Optional[TechStackProfile]:
    if repository_id is None:
        return None
    return (db.query(TechStackProfile)
            .filter(TechStackProfile.repository_id == repository_id).first())


def upsert_workspace_profile(db, workspace_id, fragment: dict) -> TechStackProfile:
    row = get_workspace_profile(db, workspace_id)
    if row is None:
        row = TechStackProfile(workspace_id=workspace_id, data=fragment or empty_fragment())
        db.add(row)
    else:
        row.data = fragment or empty_fragment()
    db.flush()
    return row


def upsert_repo_override(db, repository_id, override: dict) -> TechStackProfile:
    row = get_repo_override(db, repository_id)
    payload = override or {"add": empty_fragment(), "exclude": empty_fragment()}
    if row is None:
        row = TechStackProfile(repository_id=repository_id, data=payload)
        db.add(row)
    else:
        row.data = payload
    db.flush()
    return row


def resolve_for_repository(db, repository: Optional[Repository]) -> dict:
    """The effective palette fragment for a repository (workspace default + its override)."""
    if repository is None:
        return empty_fragment()
    ws_row = get_workspace_profile(db, getattr(repository, "workspace_id", None))
    repo_row = get_repo_override(db, repository.id)
    return resolve_fragment(ws_row.data if ws_row else None,
                            repo_row.data if repo_row else None)


# ── Agent-proposes: seed a fragment from a free-text description (wizard path 3) ──

def _coerce_fragment(parsed) -> dict:
    """Best-effort coercion of arbitrary LLM JSON into a well-formed fragment."""
    if not isinstance(parsed, dict):
        return empty_fragment()
    out = empty_fragment()
    for prov, entry in _providers(parsed).items():
        if isinstance(prov, str) and prov:
            out["providers"][prov] = {"services": _services_of(entry)}
    for cap, vals in _capabilities(parsed).items():
        if isinstance(cap, str) and cap and isinstance(vals, list):
            out["capabilities"][cap] = [v for v in vals if isinstance(v, str) and v]
    return _prune_dangling_capabilities(out)


# Dependency manifests we read to infer the stack (one HTTP GET each; missing = skipped).
_MANIFEST_FILES: tuple[str, ...] = (
    "package.json", "pnpm-workspace.yaml", "next.config.js", "next.config.mjs",
    "pom.xml", "build.gradle", "build.gradle.kts",
    "requirements.txt", "pyproject.toml", "Pipfile",
    "go.mod", "Gemfile", "composer.json", "pubspec.yaml", "Cargo.toml",
)


def extract_from_repo(db, workspace_id, owner: str, repo: str) -> dict:
    """Infer a tech-stack fragment (providers + application stacks) from a repo's
    dependency manifests, fetched via the connected GitHub App and mapped to the catalogs
    by the LLM. Advisory + fail-open — returns an empty fragment when the App isn't
    connected, no key is set, no manifests are found, or the output is unparseable. NEVER
    saved here: the human reviews/edits the proposal, then PUTs it."""
    import json
    import re

    from . import github_install, ai_stage_resolver
    from .connectors import github_api
    from .llm import call_llm

    creds = ai_stage_resolver.effective_creds(db, workspace_id, "tech_stack")
    if not creds.available:
        return empty_fragment()
    pair = github_install.workspace_token(db, workspace_id)
    if not pair:
        return empty_fragment()
    token = pair[0]

    # Gather whatever manifests exist (bounded).
    found: list[str] = []
    for path in _MANIFEST_FILES:
        content = github_api.get_file_content(token, owner, repo, path)
        if content:
            found.append(f"=== {path} ===\n{content[:6000]}")
        if len(found) >= 8:
            break
    if not found:
        return empty_fragment()

    system = (
        "You infer a team's tech stack from dependency manifests. Map ONLY what the "
        "manifests actually imply onto the given catalogs; do not invent."
    )
    user = (
        "Cloud provider catalog (provider → services):\n"
        f"{json.dumps({k: list(v.keys()) for k, v in PROVIDER_CATALOG.items()})}\n\n"
        f"Application stack catalog (category → frameworks):\n{json.dumps(STACK_CATALOG)}\n\n"
        "Repository dependency manifests:\n\"\"\"\n" + "\n\n".join(found) + "\n\"\"\"\n\n"
        "Return ONLY JSON: {\"providers\": {\"<prov>\": {\"services\": [\"<Service>\"]}}, "
        "\"stacks\": {\"<category>\": [\"<framework>\"]}}. Prefer catalog names; include a "
        "framework/service only if the manifests clearly indicate it."
    )
    raw = call_llm(system, user, model=creds.model, api_key=creds.api_key)
    if not raw:
        return empty_fragment()
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\n?", "", s)
        s = re.sub(r"\n?```$", "", s).strip()
    start, end = s.find("{"), s.rfind("}")
    if start == -1 or end == -1 or end < start:
        return empty_fragment()
    try:
        parsed = json.loads(s[start:end + 1])
    except json.JSONDecodeError:
        logger.warning("tech_stack.extract_from_repo: unparseable JSON")
        return empty_fragment()
    frag = _coerce_fragment(parsed)
    # _coerce_fragment handles providers/capabilities; add stacks.
    stacks = {}
    if isinstance(parsed, dict) and isinstance(parsed.get("stacks"), dict):
        for cat, names in parsed["stacks"].items():
            if isinstance(cat, str) and isinstance(names, list):
                stacks[cat] = [n for n in names if isinstance(n, str) and n]
    frag["stacks"] = stacks
    return frag


def propose_fragment(db, workspace_id, description: str) -> dict:
    """Ask the LLM to infer a palette fragment from a free-text stack description.

    Advisory + fail-open: no key or unparseable output → empty fragment (the wizard
    just shows nothing to confirm). The result is NEVER saved here — the human edits
    and PUTs it, per accountability.
    """
    import json
    import re

    from . import ai_stage_resolver
    from .llm import call_llm

    if not (description or "").strip():
        return empty_fragment()
    creds = ai_stage_resolver.effective_creds(db, workspace_id, "tech_stack")
    if not creds.available:
        return empty_fragment()

    system = (
        "You map a team's infrastructure description onto a structured tech-stack "
        "palette. Only include providers/services the text actually implies; do not invent."
    )
    user = (
        "From the description, list cloud/infra providers and the specific services used, "
        "and map capabilities (e.g. queue, cache, relational_db, object_storage, compute, "
        "search) to the service that provides them.\n\n"
        f"Description:\n\"\"\"\n{description}\n\"\"\"\n\n"
        'Return ONLY JSON shaped exactly as:\n'
        '{"providers": {"<provider>": {"services": ["<Service>", ...]}}, '
        '"capabilities": {"<capability>": ["<provider>:<Service>", ...]}}'
    )
    raw = call_llm(system, user, model=creds.model, api_key=creds.api_key)
    if not raw:
        return empty_fragment()
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\n?", "", s)
        s = re.sub(r"\n?```$", "", s).strip()
    start, end = s.find("{"), s.rfind("}")
    if start == -1 or end == -1 or end < start:
        return empty_fragment()
    try:
        parsed = json.loads(s[start:end + 1])
    except json.JSONDecodeError:
        logger.warning("tech_stack.propose_fragment: unparseable JSON")
        return empty_fragment()
    return _coerce_fragment(parsed)
