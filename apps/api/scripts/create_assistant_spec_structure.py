#!/usr/bin/env python3
"""Create the SpecSection + AcceptanceCriterion records for the
"Embedded Agentic Assistant" product spec via the sanctioned REST API.

Section/AC creation requires a HUMAN JWT (Depends(get_current_user)) — the agent
X-API-Key cannot create spec structure. So this script needs your bearer token.

Usage:
    export GPM_TOKEN="<your JWT>"          # from web app localStorage 'token', or /auth/login
    # optional overrides:
    #   export GPM_API=https://api-production-55536.up.railway.app
    python3 create_assistant_spec_structure.py

It is re-run safe-ish: it lists existing sections first and skips any whose title
already exists, so a partial run can be resumed without duplicating.
"""

import os
import sys
import json
import urllib.request
import urllib.error

API = os.environ.get("GPM_API", "https://api-production-55536.up.railway.app").rstrip("/")
TOKEN = os.environ.get("GPM_TOKEN", "").strip()
OWNER = "marut"
REPO = "atlas"
DOC_ID = "7222c0ad-5710-4408-a69e-0bb08c7e9065"  # Embedded Agentic Assistant product spec

BASE = f"{API}/api/v1/repos/{OWNER}/{REPO}/documents/{DOC_ID}"

# (title, content) — one per FR. Position is the list index.
SECTIONS = [
    ("FR-1 Context bus (perception)",
     "A client-side store, mounted app-wide (AssistantProvider in app/(app)/layout.tsx), "
     "that captures the user's live context — current route, entity type/id, current "
     "selection, recent user actions — and exposes it to the assistant. Pages publish to "
     "it; the assistant subscribes. This is the one net-new primitive everything depends on."),
    ("FR-2 Durable nudge store",
     "A persisted nudges domain (model + service + API) replacing the current in-memory "
     "notifications store for assistant output. A nudge has: target user, workspace/repo "
     "scope, kind, severity, title, body, suggested action(s), optional target attn_id, "
     "status (new|seen|accepted|dismissed), created/expires timestamps."),
    ("FR-3 Intervention engine — deterministic rules",
     "Pure-function rules that evaluate workspace/user state and emit nudges. v1: run went "
     "stale; spec has no acceptance criteria; PR merged but AC not marked met; issue claimed "
     "with no commits for N days; unread-mentions summary. Runs client-side on context-bus "
     "changes and via a Celery pass for background/cross-entity detection."),
    ("FR-4 Intervention engine — LLM judgment (phase 2)",
     "A bounded, fail-open tool-using loop (pattern of known_issue_agent.py) that, given "
     "assembled context, decides whether there is a non-obvious insight worth surfacing. "
     "Routed through workspace_llm.resolve_for_workspace and gated like SPEC_EXTRACTION_ENABLED."),
    ("FR-5 Persistent assistant dock",
     "A globally-mounted, collapsible panel (Radix sheet) showing the nudge feed and a "
     "conversational thread. Mounted in app/(app)/layout.tsx alongside providers."),
    ("FR-6 Attention/spotlight primitive",
     "A controller that, given a registered data-attn-id, scrolls the element into view, "
     "dims the rest of the page, and pulses/rings the target with an attached message. The "
     "differentiating capability: the assistant can point the user's eye at a specific pixel."),
    ("FR-7 Toasts & Cmd-K (progressive)",
     "Low-friction nudges render as sonner toasts with an action button. A Cmd-K command "
     "palette provides an ask-anything entry point (phase 2)."),
    ("FR-8 Client action registry (act)",
     "A typed registry of app actions (navigate, createIssue, applySpecEdit, claimWork, "
     "markACMet, openRun, requeueRun, ...). Each action tagged execute (agent may invoke) or "
     "release (must be a human-confirmed button). The registry enforces the tag — enforcing "
     "accountability-sits-with-humans."),
    ("FR-9 Real-time nudge delivery",
     "Nudges pushed to the browser over an assistant/nudge topic added to run_stream, "
     "consumed by an EventSource in the dock (pattern of use-fleet-stream.ts), with polling "
     "fallback."),
    ("FR-10 Token streaming for chat (phase 2)",
     "A text/event-stream endpoint that streams Anthropic tokens (messages.stream) using the "
     "existing ?token= SSE auth pattern, so the conversational surface feels live."),
    ("FR-11 Learning loop",
     "Accepted/dismissed nudge outcomes are recorded and queryable, to tune rule thresholds "
     "and LLM prompts over time."),
]

# (section_title, description, category, verification_method)
# verification_method left None (=> manual) for now; flip automated ones to
# "automated:<test_ref>" once the tests exist.
ACS = [
    ("FR-1 Context bus (perception)",
     "A page can publish its context to the context bus and the assistant can read the "
     "current {route, entityType, entityId} — covered by a unit/integration test.",
     "functional", None),
    ("FR-2 Durable nudge store",
     "Creating a nudge persists it; it survives an API restart and is returned by the nudges "
     "list endpoint scoped to the target user (regression guard against the in-memory store).",
     "functional", None),
    ("FR-2 Durable nudge store",
     "Dismissing a nudge persists the dismissed state; it does not reappear on reload.",
     "functional", None),
    ("FR-3 Intervention engine — deterministic rules",
     "The 'run went stale' rule emits exactly one nudge when a run's last_seen exceeds the "
     "timeout, and does not re-emit while unresolved — covered by a test.",
     "functional", None),
    ("FR-4 Intervention engine — LLM judgment (phase 2)",
     "LLM-judgment nudges are gated: with the feature flag off or no resolved workspace LLM "
     "creds, no LLM call is made and the pipeline fails open (no error surfaced).",
     "functional", None),
    ("FR-5 Persistent assistant dock",
     "The assistant dock is reachable from any authed page and shows the current user's open "
     "nudges.",
     "ux", None),
    ("FR-6 Attention/spotlight primitive",
     "When a nudge with a target attn_id is surfaced, clicking it scrolls the target into "
     "view and visibly spotlights it (screenshot/video evidence).",
     "ux", None),
    ("FR-8 Client action registry (act)",
     "The action registry rejects/omits release-tagged actions from agent-invocable tools; "
     "only execute actions are callable by the assistant (enforces accountability-sits-with-humans).",
     "security", None),
    ("FR-9 Real-time nudge delivery",
     "A nudge pushed server-side appears in the browser within the SSE latency budget without "
     "a full-page reload (falls back to polling if SSE drops).",
     "performance", None),
    ("FR-11 Learning loop",
     "Accepted/dismissed outcomes are recorded and retrievable for a given nudge.",
     "functional", None),
]


def _req(method, url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def main():
    if not TOKEN:
        sys.exit("Set GPM_TOKEN to your human JWT first (see module docstring).")

    # Existing sections (resume-safe).
    status, existing = _req("GET", f"{BASE}/sections")
    if status != 200:
        sys.exit(f"Could not list sections ({status}): {existing}")
    by_title = {s["title"]: s["id"] for s in existing}

    for pos, (title, content) in enumerate(SECTIONS):
        if title in by_title:
            print(f"= section exists: {title}")
            continue
        st, res = _req("POST", f"{BASE}/sections",
                       {"title": title, "content": content, "position": pos})
        if st not in (200, 201):
            sys.exit(f"! section failed ({st}): {title} -> {res}")
        by_title[title] = res["id"]
        print(f"+ section: {title}  ({res['id']})")

    # Existing ACs per section (resume-safe). ACs have no natural key, so we dedup
    # on the description text — fetched lazily and cached per section id, so a re-run
    # skips ACs that already exist instead of duplicating them.
    acs_by_section: dict = {}

    def _existing_ac_descs(sec_id):
        if sec_id not in acs_by_section:
            st, existing = _req("GET", f"{BASE}/sections/{sec_id}/acceptance-criteria")
            if st != 200:
                sys.exit(f"Could not list ACs for section {sec_id} ({st}): {existing}")
            acs_by_section[sec_id] = {a["description"] for a in existing}
        return acs_by_section[sec_id]

    for sec_title, desc, category, vm in ACS:
        sec_id = by_title.get(sec_title)
        if not sec_id:
            print(f"! no section for AC (skipped): {sec_title}")
            continue
        if desc in _existing_ac_descs(sec_id):
            print(f"= AC exists on {sec_title}: {desc[:60]}...")
            continue
        payload = {"description": desc, "category": category, "position": 0}
        if vm:
            payload["verification_method"] = vm
        st, res = _req("POST", f"{BASE}/sections/{sec_id}/acceptance-criteria", payload)
        if st not in (200, 201):
            print(f"! AC failed ({st}) on {sec_title}: {res}")
            continue
        acs_by_section[sec_id].add(desc)
        print(f"  + AC on {sec_title}: {desc[:60]}...")

    print("\nDone. Open the spec in the app to review the sections + ACs.")


if __name__ == "__main__":
    main()
