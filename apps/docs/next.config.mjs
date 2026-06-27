import { createMDX } from 'fumadocs-mdx/next';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const __dirname = dirname(fileURLToPath(import.meta.url));
// In the pnpm workspace, dependencies (incl. `next`) are hoisted to the
// monorepo root's .pnpm store and symlinked into each app. Turbopack and
// output-file tracing must root there to resolve them.
const monorepoRoot = join(__dirname, '..', '..');

/** @type {import('next').NextConfig} */
const config = {
  reactStrictMode: true,
  // Mount the entire docs app under /docs so it can be proxied behind the main
  // web app at <main-domain>/docs. basePath also prefixes asset URLs
  // (/docs/_next/...), avoiding a collision with the web app's own /_next.
  basePath: '/docs',
  // Self-contained server bundle for the production Docker image.
  output: 'standalone',
  // Next 16 runs Turbopack: pin its project root to the workspace root so the
  // hoisted `next` package (one level up in the .pnpm store) is resolvable.
  turbopack: { root: monorepoRoot },
  // Trace the standalone bundle from the workspace root so hoisted deps are
  // included.
  outputFileTracingRoot: monorepoRoot,
};

const withMDX = createMDX();

export default withMDX(config);
