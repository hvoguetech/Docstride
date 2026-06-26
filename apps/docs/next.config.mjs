import { createMDX } from 'fumadocs-mdx/next';
import { fileURLToPath } from 'node:url';
import { dirname } from 'node:path';

const __dirname = dirname(fileURLToPath(import.meta.url));

/** @type {import('next').NextConfig} */
const config = {
  reactStrictMode: true,
  // Mount the entire docs app under /docs so it can be proxied behind the main
  // web app at <main-domain>/docs. basePath also prefixes asset URLs
  // (/docs/_next/...), avoiding a collision with the web app's own /_next.
  basePath: '/docs',
  // Self-contained server bundle for the production Docker image.
  output: 'standalone',
  // Scope dependency tracing to this app (the repo has sibling lockfiles that
  // would otherwise be inferred as the workspace root).
  outputFileTracingRoot: __dirname,
};

const withMDX = createMDX();

export default withMDX(config);
