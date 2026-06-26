FROM node:20-alpine AS base

WORKDIR /app
RUN corepack enable && corepack prepare pnpm@9.15.4 --activate

# ── Dependencies ──
# --ignore-scripts: the `fumadocs-mdx` postinstall needs source.config.ts +
# content/, which aren't present in this layer. .source is generated at build
# time by the fumadocs-mdx Next plugin instead.
FROM base AS deps
COPY package.json pnpm-lock.yaml* ./
RUN pnpm install --frozen-lockfile --ignore-scripts 2>/dev/null || pnpm install --ignore-scripts

# ── Build ──
FROM base AS builder
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN pnpm build

# ── Production ──
FROM base AS runner
ENV NODE_ENV=production

RUN addgroup --system --gid 1001 nodejs && adduser --system --uid 1001 nextjs

COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs
EXPOSE 3100
ENV PORT=3100
# Next's standalone server honours $PORT (Railway injects it at runtime).
CMD ["node", "server.js"]
