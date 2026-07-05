#!/usr/bin/env python3
"""Create the SpecSection + AcceptanceCriterion records for the
"PR ↔ spec-version traceability" spec (atlas #180) via the sanctioned REST API.

Section/AC creation requires a HUMAN JWT (Depends(get_current_user)) — the agent
X-API-Key cannot create spec structure. So this script needs YOUR bearer token.

Usage:
    export GPM_TOKEN="<your JWT>"          # web app localStorage 'authToken', or POST /auth/login
    # optional overrides:
    #   export GPM_API=https://api-production-55536.up.railway.app
    #   export GPM_DOC_ID=<spec doc id>    # defaults to the #180 spec below
    python3 create_pr_spec_version_structure.py

Re-run safe: it lists existing sections/ACs first and skips any that already exist
(sections dedup on title, ACs on description), so a partial run resumes cleanly.
The spec must be UNLOCKED (a locked spec freezes its structure).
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
# Spec: "PR ↔ spec-version traceability" (linked to issue #180).
DOC_ID = os.environ.get("GPM_DOC_ID", "60ca3e4a-bad5-46c0-b6c4-819efd32f465").strip()

BASE = f"{API}/api/v1/repos/{OWNER}/{REPO}/documents/{DOC_ID}"

# (title, content) — position is the list index.
SECTIONS = [
    ("Data model — spec_document_id + spec_revision_id",
     "Add two nullable FK columns to `linked_pull_requests`: `spec_document_id` -> "
     "documents(id) ON DELETE SET NULL, and `spec_revision_id` -> document_revisions(id) "
     "ON DELETE SET NULL. Index `spec_revision_id` for the by-revision query. Additive and "
     "nullable so existing rows (and PR links with no linked spec) keep NULL."),
    ("Link-time stamping",
     "Extend `_capture_spec_revision` (app/services/run_lifecycle.py) to also return the "
     "document_id, then in `link_pull_request` (app/api/linked_prs.py) resolve the issue's "
     "primary linked spec — the same deterministic 'oldest linked doc with a current revision' "
     "pick runs use — and persist `spec_document_id` + `spec_revision_id` on the row. "
     "Best-effort: an issue with no linked spec still links, leaving both NULL."),
    ("API serialization + stale flag",
     "Serialize `spec_document_id`, `spec_revision_id`, `spec_revision_number`, and a derived "
     "`spec_is_stale` (= spec_revision_id != Document.current_revision_id) in the linked-PR "
     "list/detail responses."),
    ("By-revision read path",
     "Add a read endpoint listing the PRs recorded against a given spec document revision, "
     "e.g. GET /repos/{owner}/{repo}/documents/{doc_id}/pull-requests?revision=N, for the spec page."),
    ("UX surfaces",
     "On the spec/document page, show the PRs committed against each revision with a 'stale' "
     "marker when the PR's revision != the doc's current revision. On the issue's linked-PR "
     "list, show the spec + revision each PR targeted."),
    ("Compatibility & regression guard",
     "Existing PR-linking behaviour and traceability (issue/commit links, close gates) are "
     "unchanged; the new columns are additive and nullable; no historical backfill."),
]

# (section_title, description, category, verification_method)
# verification_method left None (=> manual); flip to "automated:<test_ref>" once tests exist.
ACS = [
    ("Data model — spec_document_id + spec_revision_id",
     "`linked_pull_requests` has nullable `spec_document_id` + `spec_revision_id`; the migration "
     "is additive (existing rows NULL) and downgrade drops both columns.",
     "functional", None),
    ("Link-time stamping",
     "Linking a PR to an issue that has a linked spec stamps both columns with the spec's current "
     "revision at link time; an issue with no linked spec links successfully with both NULL.",
     "functional", None),
    ("API serialization + stale flag",
     "Linked-PR API responses expose the spec document id, revision id, revision number, and a "
     "derived stale flag.",
     "functional", None),
    ("By-revision read path",
     "A read path returns the PRs recorded against a given spec document revision.",
     "functional", None),
    ("Compatibility & regression guard",
     "Existing PR-linking behaviour and traceability (issue/commit links, close gates) is "
     "unchanged after the feature ships.",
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

    # Existing ACs per section (resume-safe), deduped on description text.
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
