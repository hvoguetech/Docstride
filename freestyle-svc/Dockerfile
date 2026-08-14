# freestyle-svc image for Railway. This service itself only needs Node — all repo/app work
# (clone, install, dev server) happens INSIDE the Freestyle VM, not here.
FROM node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm install
COPY tsconfig.json ./
COPY src ./src
RUN npm run build

FROM node:22-slim AS runtime
WORKDIR /app
ENV NODE_ENV=production
COPY package.json package-lock.json* ./
RUN npm install --omit=dev
COPY --from=build /app/dist ./dist
# Greenfield starter templates (atlas #590). Bundled WITH the service so the scaffold path uploads
# them into the preview VM at boot — decoupled from the Freestyle snapshot (no image rebuild to add
# or update a starter, and no risk of a full-snapshot rebuild regressing the baked toolchain/skills).
COPY starters ./starters
EXPOSE 3000
CMD ["node", "dist/server.js"]
