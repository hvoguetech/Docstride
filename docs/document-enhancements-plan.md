# Document enhancements — change requests against a true master copy

_Issue: [#110](https://github.com/hvoguetech/ai-enalbed-git-project-management/issues/110)_

## The problem

A document already has versions (`document_revisions`). Versions are the wrong home for a
**proposal**. "v7" cannot record who asked for a change, why they asked, or — the part that actually
matters at review time — whether the change **rewrites something the document already says** or merely
adds something new. Teams end up with a stack of near-identical versions and no single copy anyone can
point at as authoritative.

## The shape of the fix

* **One master copy, never forked.** The document itself is the master: `documents.current_revision_id`.
  Nothing in this feature creates a parallel document.
* **An enhancement is a proposal filed beside the master** (`document_enhancements`): a title, a
  rationale, and the markdown it wants the master to carry. Referenced as `E-1`, `E-2`, … per document.
* **Impact is detected, not asserted.** A proposal is split into structural sections (a heading and its
  body — the same keying `section_merge` already uses) and matched against the master:

  | status      | meaning                                                     |
  |-------------|-------------------------------------------------------------|
  | `added`     | the master has no such section — purely additive             |
  | `modified`  | the section **exists** and the proposal rewrites it           |
  | `removed`   | the proposal asks to drop an existing section                 |
  | `unchanged` | byte-identical to what the master already says (a no-op)      |

  An enhancement with only `added` entries is `additive`; anything that touches existing text is
  `modifying` and is flagged everywhere it appears. This is the "identify it" the issue asks for.
* **Accepting merges into the master as exactly one new revision**, whose summary is `E-3: <title>`, and
  records `applied_revision_number` on the enhancement. Rejecting or withdrawing leaves the master alone
  and keeps the record.
* **The master carries links back.** `GET …/master` returns the master section by section, each with the
  enhancements that authored it — plus `unanchored_enhancements` for accepted changes whose sections a
  later edit renamed or removed, so the history never quietly lies.
* **Drift is caught.** A proposal pins the revision it was written against. If the master moves under the
  sections it rewrites, it is flagged `is_stale` and accepting is refused (409) until `force: true` — a
  stale proposal must not silently clobber someone else's edit.

## Deliberate boundaries

* **A locked master refuses the merge (423).** Approval freezes a spec on purpose; unlocking is a
  logged, deliberate act. Enhancements can still be *filed* and *classified* against a locked
  document — that is the useful half — but merging one needs the master unlocked first.
* **Removing a section is not authoring one.** A pure-removal enhancement links to no section in the
  master, and is not reported as a dangling link.
* **The working draft is ignored.** An enhancement is filed against what the document authoritatively
  says today (`current_revision_id`), never against an in-flight draft.
* **Acceptance is a human act.** Nothing auto-merges.

## Surfaces

| Path | |
|---|---|
| `app/services/doc_enhancements.py` | all detection + merge logic, pure functions, no DB |
| `app/models/document.py` › `DocumentEnhancement` | the row |
| `app/api/document_enhancements.py` | routes, mounted twice (repo-bound and workspace-level docs) |
| `alembic/versions/…_0153_document_enhancements.py` | `document_enhancements` table |
| `apps/web/components/documents/enhancements-panel.tsx` | the rail panel (list · file · decide · master) |

### API

Under both `/repos/{owner}/{repo}/documents/{doc_id}` and `/workspaces/{slug}/documents/{doc_id}`:

```
GET    /enhancements[?status=open,accepted,…]   list, newest first, each with its live impact
POST   /enhancements                            file one (master untouched)
POST   /enhancements/preview                    dry-run classification — no row created
GET    /enhancements/{id}                       one, with fresh impact + drift
PATCH  /enhancements/{id}                       edit while open (re-classifies + re-bases)
POST   /enhancements/{id}/accept                merge into the master as one new revision
POST   /enhancements/{id}/reject                close it; master untouched
POST   /enhancements/{id}/withdraw              author-only; master untouched
GET    /master                                  the master copy + per-section enhancement links
```

`POST /enhancements` takes `{title, proposed_text, body?, target_section?, removed_sections?}`.
`target_section` accepts a section key (`"overview"`) or the heading as written (`"## Overview"`); with
it set, a bare `proposed_text` is understood as the replacement body for that section. Without it, text
that starts with a `##` heading is taken as-is, and text that doesn't becomes a new section named after
the enhancement's title.

## Tests

* `apps/api/tests/test_doc_enhancements.py` — detection, normalization, merge, drift, provenance (no DB).
* `apps/api/tests/test_document_enhancements_api.py` — the API end to end against a real Postgres.
