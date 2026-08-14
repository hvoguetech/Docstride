# Atlas Hocuspocus (real-time collab) image for Railway — atlas #602.
# Self-contained npm build (NOT part of the pnpm workspace), mirroring freestyle-svc so it builds
# cleanly from a pinned rootDirectory (/hocuspocus) on a repo-root upload.
FROM node:22-slim AS runtime
WORKDIR /app
ENV NODE_ENV=production
COPY package.json package-lock.json* ./
RUN npm install --omit=dev
COPY server.js ./
EXPOSE 3000
CMD ["node", "server.js"]
