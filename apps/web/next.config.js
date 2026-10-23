/** @type {import('next').NextConfig} */
const nextConfig = {
  output: 'standalone',
  // Hide the floating Next.js dev-tools "N" badge in development.
  devIndicators: false,
  serverExternalPackages: [],
  images: {
    domains: ['localhost', '127.0.0.1'],
    remotePatterns: [
      {
        protocol: 'https',
        hostname: '**',
      },
    ],
  },
  env: {
    API_URL: process.env.NEXT_PUBLIC_API_URL || 'http://localhost:4000',
  },
  // The top-nav "Docs" tab links to the self-contained user guide served statically from
  // public/user-guide.html. (The old /docs → Fumadocs rewrite was removed when that
  // standalone docs app was retired; the user guide is now the single authoritative doc.)
}

// Bundle analysis: `pnpm analyze` sets ANALYZE=true and runs a webpack `next build`, writing
// interactive treemaps to .next/analyze/ (client.html, nodejs.html, edge.html) and opening
// them in the browser (set ANALYZE_OPEN=false to only write the files, e.g. in CI).
// Required lazily so normal/production builds never need the devDependency installed.
if (process.env.ANALYZE === 'true') {
  const withBundleAnalyzer = require('@next/bundle-analyzer')({
    enabled: true,
    openAnalyzer: process.env.ANALYZE_OPEN !== 'false',
  })
  module.exports = withBundleAnalyzer(nextConfig)
} else {
  module.exports = nextConfig
}
