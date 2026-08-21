# parse-svc (atlas #648)

High-fidelity document parsing (PDF / Word / PPTX → markdown) via **Docling**, isolated in its own
service so the heavy parsing/model deps stay out of `api` and `graph-svc`.

Atlas calls `POST /parse` from `doc_import.parse_to_markdown` when `PARSE_SVC_URL` is set, and **falls
back to its in-process pypdf/python-docx parser** on any failure — so parse-svc is a fidelity upgrade,
never a hard dependency.

## API
- `GET  /health` — liveness (no auth).
- `POST /parse` — multipart `file=@doc.pdf`; header `X-Internal-Token: $PARSE_SVC_TOKEN`. Returns
  `{title, markdown, chars}`. `415` = unsupported / no extractable text (caller falls back), `413` = too large.

## Env
- `PARSE_SVC_TOKEN` — shared service-to-service secret (Atlas sends it as `X-Internal-Token`). Required.
- `PORT` (default 8000), `WEB_CONCURRENCY` (default 1 — a parse holds the layout model in RAM),
  `PARSE_MAX_UPLOAD_BYTES` (default 25 MB).

## Notes
- OCR is OFF in this first cut: a scanned/image-only PDF returns `415` ("no extractable text") rather than
  silently importing an empty doc. OCR is a follow-up.
- Docling downloads its layout models on the **first** parse (ephemeral cache) — the first request after a
  cold start is slow; later ones are fast. Attach a volume at `/app/.cache` to persist models if needed.

## Deploy
Own Dockerfile + pinned `rootDirectory=apps/parse-svc`; not in `ALL_SERVICES` — deploy explicitly:
`REF=origin/<mainline> ENVIRONMENT=production ./scripts/deploy.sh parse-svc` (after the Railway service exists).
