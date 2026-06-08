/** @type {import('next').NextConfig} */
const nextConfig = {
  serverExternalPackages: [],
  images: {
    domains: ['localhost', '127.0.0.1']
  },
  env: {
    API_URL: process.env.API_URL || 'http://localhost:4000'
  }
}

module.exports = nextConfig