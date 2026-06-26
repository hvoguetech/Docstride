# Atlas Docs

Product documentation for Atlas, built with [Fumadocs](https://fumadocs.dev).

## How it's served

This is a standalone Next.js app, but it is **mounted under `/docs` on the main
web app's domain** — users never see a separate port.

- The app sets `basePath: '/docs'` (`next.config.mjs`), so every route and asset
  is served under `/docs` (e.g. `/docs/ci-cd`, `/docs/_next/...`). This avoids any
  `/_next` asset collision with `apps/web`.
- `apps/web` proxies `/docs` and `/docs/:path*` to this app via a `rewrites()` rule
  in its `next.config.js`. Set `DOCS_URL` there to this app's deployed URL in prod
  (defaults to `http://localhost:3100` in dev).
- A "Docs" link in the web app's main nav points at `/docs` (a full navigation,
  since it crosses into this app).

## Develop

Run both apps; visit the docs through the web app at `http://localhost:3000/docs`,
or this app directly at `http://localhost:3100/docs`.

```bash
pnpm install
pnpm --filter @gh-projects-clone/docs dev   # docs app on :3100
pnpm --filter @gh-projects-clone/web dev    # web app on :3000 (proxies /docs)
```

`postinstall` runs `fumadocs-mdx`, which generates the `.source/` folder from
`content/docs/`. If types for `collections/server` look missing, run it manually:

```bash
pnpm --filter @gh-projects-clone/docs exec fumadocs-mdx
```

## Content

Docs live in `content/docs/*.mdx`. Navigation order is controlled by
`content/docs/meta.json`. Each page has frontmatter (`title`, `description`).

## Build

```bash
pnpm --filter @gh-projects-clone/docs build
```
