/** @type {import('next').NextConfig} */
const nextConfig = {
  output: 'standalone',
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
  // Serve the standalone Fumadocs docs app (apps/docs, mounted under /docs)
  // behind this app's domain, so it appears as <main-domain>/docs. In prod set
  // DOCS_URL to the deployed docs URL.
  async rewrites() {
    const docsUrl = process.env.DOCS_URL || 'http://localhost:3100'
    return [
      { source: '/docs', destination: `${docsUrl}/docs` },
      { source: '/docs/:path*', destination: `${docsUrl}/docs/:path*` },
    ]
  },
}

module.exports = nextConfig
