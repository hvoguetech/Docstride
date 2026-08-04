#!/usr/bin/env bash
# Package ros-cli (with whatever skills are baked into assets/skills/) into a downloadable zip
# that a recipient unzips and runs with `npx . init --offline` — no npm publish, no key, no network.
#
# Refresh the baked skills FIRST if you want current ones:
#   node bin/cli.mjs bundle marut/atlas --key gpc_…     # from the live platform API
#   node bin/cli.mjs bundle --from <dir>                # from a local <slug>/SKILL.md dir (no key/network)
# Then:
#   scripts/pack-zip.sh            # → dist/ros-skills.zip (+ copies into apps/web/public if present)
set -euo pipefail

CLI="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"      # packages/cli
OUT="${OUT:-$CLI/dist/ros-skills.zip}"

command -v zip >/dev/null || { echo "✗ 'zip' not found on PATH"; exit 1; }
if [ ! -d "$CLI/assets/skills" ] || [ -z "$(ls -A "$CLI/assets/skills" 2>/dev/null)" ]; then
  echo "✗ no baked skills in assets/skills/ — run 'node bin/cli.mjs bundle …' first"; exit 1
fi

mkdir -p "$(dirname "$OUT")"; rm -f "$OUT"
# Ship exactly the package's declared files (matches package.json "files"): no node_modules/.git/dist.
( cd "$CLI" && zip -rq "$OUT" bin src assets package.json README.md )
echo "✓ wrote $OUT ($(du -h "$OUT" | cut -f1 | tr -d ' '))"

# Serve it from the web app's public/ so the docs page can link to /ros-skills.zip.
PUB="$(cd "$CLI/../../apps/web/public" 2>/dev/null && pwd || true)"
if [ -n "$PUB" ]; then
  cp "$OUT" "$PUB/ros-skills.zip"
  echo "✓ copied to apps/web/public/ros-skills.zip (served at /ros-skills.zip)"
fi

echo
echo "recipient:  unzip ros-skills.zip -d ros && cd ros && npx . init --offline --global"
