import { createMDX } from 'fumadocs-mdx/next';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { existsSync } from 'node:fs';

const __dirname = dirname(fileURLToPath(import.meta.url));
// In the full monorepo (dev), dependencies (incl. `next`) are hoisted to the
// monorepo root's .pnpm store and symlinked into each app, so Turbopack and
// output-file tracing must root there to resolve them.
//
// In the standalone Docker image we deploy ONLY apps/docs (deps installed locally,
// no monorepo present). There the tracing root MUST be the app itself — rooting at
// "../.." would escape to "/" and make Next emit the standalone server.js under a
// nested path, so `node server.js` (the Dockerfile CMD) can't find it → crash.
// Detect the monorepo by its workspace marker and fall back to the app dir.
const monorepoRoot = join(__dirname, '..', '..');
const tracingRoot = existsSync(join(monorepoRoot, 'pnpm-workspace.yaml'))
  ? monorepoRoot
  : __dirname;

/** @type {import('next').NextConfig} */
const config = {
  reactStrictMode: true,
  // Mount the entire docs app under /docs so it can be proxied behind the main
  // web app at <main-domain>/docs. basePath also prefixes asset URLs
  // (/docs/_next/...), avoiding a collision with the web app's own /_next.
  basePath: '/docs',
  // Self-contained server bundle for the production Docker image.
  output: 'standalone',
  // Next 16 runs Turbopack: pin its project root so the `next` package resolves
  // (monorepo root in dev; the app itself in the standalone Docker build).
  turbopack: { root: tracingRoot },
  // Trace the standalone bundle from the same root so server.js lands at
  // .next/standalone/server.js (what the Dockerfile CMD expects).
  outputFileTracingRoot: tracingRoot,
};

const withMDX = createMDX();

export default withMDX(config);
