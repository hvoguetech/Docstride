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

module.exports = nextConfig
