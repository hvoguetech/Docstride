#!/usr/bin/env bash
# Pull your workspace's skills onto THIS machine — the mirror image of "Publish to bucket".
#
# "Install must-have skills" / "Publish to bucket" put skills in the server DB and the object
# bucket that MANAGED agent runs hydrate from. They do NOT touch your laptop. This script pulls
# your workspace's active skills through the ros API and writes each as a local Claude Code
# skill at .claude/skills/<slug>/SKILL.md, so your OWN local Claude Code sessions auto-load them
# (instead of pulling each on demand via the get_skill MCP tool).
#
# It writes into the CURRENT directory's .claude/skills, so run it from your project root.
# Skills that are already committed to the repo (git-tracked) are left untouched unless --force,
# so it never clobbers your instance skill (e.g. ros-workflow) or hand-authored skills.
#
# Auth: an AGENT API key (gpc_…) from the workspace Team page. If you've already run
# setup-telemetry.sh, this reuses the token + endpoint from .claude/telemetry.env automatically.
# owner/repo default to the ros MCP headers in .mcp.json (override with --owner/--repo).
#
# Usage:
#   scripts/pull-skills.sh                                  # reuse .claude/telemetry.env + .mcp.json
#   scripts/pull-skills.sh --token gpc_XXXX                 # explicit token → production
#   scripts/pull-skills.sh --owner marut --repo atlas       # explicit repo
#   scripts/pull-skills.sh --local                          # target localhost:4000
#   scripts/pull-skills.sh --dry-run                        # show what would be written
#   scripts/pull-skills.sh --force                          # also overwrite git-tracked skills
set -euo pipefail

PROD_BASE="https://api-production-55536.up.railway.app/api/v1"
LOCAL_BASE="http://localhost:4000/api/v1"

PROJECT_DIR="$PWD"
TOKEN=""
OWNER=""
REPO=""
API_BASE=""
DRY_RUN=0
FORCE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --token)   TOKEN="${2:-}"; shift 2 ;;
    --owner)   OWNER="${2:-}"; shift 2 ;;
    --repo)    REPO="${2:-}"; shift 2 ;;
    --url)     API_BASE="${2:-}"; shift 2 ;;    # full base incl. /api/v1
    --local)   API_BASE="$LOCAL_BASE"; shift ;;
    --dir)     PROJECT_DIR="${2:-}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --force)   FORCE=1; shift ;;
    -h|--help) grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

command -v curl >/dev/null 2>&1 || { echo "error: curl is required." >&2; exit 2; }
command -v jq   >/dev/null 2>&1 || { echo "error: jq is required (brew install jq)." >&2; exit 2; }

ENV_FILE="$PROJECT_DIR/.claude/telemetry.env"
MCP_JSON="$PROJECT_DIR/.mcp.json"
SKILLS_DIR="$PROJECT_DIR/.claude/skills"

# ── Resolve token: --token, else the one setup-telemetry.sh wrote ───────────────
if [ -z "$TOKEN" ] && [ -f "$ENV_FILE" ]; then
  # shellcheck disable=SC1090
  TOKEN="$(. "$ENV_FILE" >/dev/null 2>&1; printf '%s' "${CLAUDE_TRACE_TOKEN:-}")"
fi
if [ -z "$TOKEN" ]; then
  echo "error: no token. Pass --token gpc_… (Team page → Create agent) or run setup-telemetry.sh first." >&2
  exit 2
fi

# ── Resolve API base: --url/--local, else derive from telemetry.env, else prod ──
if [ -z "$API_BASE" ] && [ -f "$ENV_FILE" ]; then
  TRACE_URL="$(. "$ENV_FILE" >/dev/null 2>&1; printf '%s' "${CLAUDE_TRACE_URL:-}")"
  # CLAUDE_TRACE_URL is .../api/v1/telemetry — strip the trailing /telemetry to get the base.
  [ -n "$TRACE_URL" ] && API_BASE="${TRACE_URL%/telemetry}"
fi
[ -z "$API_BASE" ] && API_BASE="$PROD_BASE"
API_BASE="${API_BASE%/}"

# ── Resolve owner/repo: flags, else the ros MCP headers in .mcp.json ────────────
if { [ -z "$OWNER" ] || [ -z "$REPO" ]; } && [ -f "$MCP_JSON" ]; then
  [ -z "$OWNER" ] && OWNER="$(jq -r '.mcpServers.ros.headers["X-GPM-Owner"] // empty' "$MCP_JSON" 2>/dev/null)"
  [ -z "$REPO" ]  && REPO="$(jq -r '.mcpServers.ros.headers["X-GPM-Repo"] // empty' "$MCP_JSON" 2>/dev/null)"
fi
if [ -z "$OWNER" ] || [ -z "$REPO" ]; then
  echo "error: could not resolve owner/repo. Pass --owner <o> --repo <r> (or add them to .mcp.json)." >&2
  exit 2
fi

REPO_URL="$API_BASE/repos/$OWNER/$REPO/skills"
echo "→ pulling skills for $OWNER/$REPO from $API_BASE"
echo "  into $SKILLS_DIR"

# ── List the workspace's active skills ──────────────────────────────────────────
LIST="$(mktemp)"; trap 'rm -f "$LIST"' EXIT
code="$(curl -s -m 30 -o "$LIST" -w '%{http_code}' -H "X-API-Key: $TOKEN" "$REPO_URL")"
if [ "$code" = "401" ] || [ "$code" = "403" ]; then
  echo "✗ auth rejected (HTTP $code) — check the token / repo access." >&2; exit 1
elif [ "${code:0:1}" != "2" ]; then
  echo "✗ list failed (HTTP $code): $(head -c 300 "$LIST")" >&2; exit 1
fi

SLUGS=()
while IFS= read -r s; do [ -n "$s" ] && SLUGS+=("$s"); done < <(jq -r '.[].slug' "$LIST" 2>/dev/null)
if [ "${#SLUGS[@]}" -eq 0 ]; then
  echo "• no active skills for this workspace (install them in Workspace → Skills first)."
  exit 0
fi
echo "  found ${#SLUGS[@]} skill(s): ${SLUGS[*]}"
echo ""

in_git() { git -C "$PROJECT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; }
tracked() { in_git && git -C "$PROJECT_DIR" ls-files --error-unmatch "$1" >/dev/null 2>&1; }

wrote=0; skipped=0
for slug in "${SLUGS[@]}"; do
  [ -z "$slug" ] && continue
  dest_dir="$SKILLS_DIR/$slug"
  dest="$dest_dir/SKILL.md"
  rel="${dest#"$PROJECT_DIR"/}"

  # Never clobber a skill that's committed to the repo (e.g. your instance skill) unless --force.
  if [ "$FORCE" != "1" ] && [ -f "$dest" ] && tracked "$rel"; then
    echo "• skip $slug — git-tracked (committed); use --force to overwrite"
    skipped=$((skipped + 1))
    continue
  fi

  body_file="$(mktemp)"
  code="$(curl -s -m 30 -o "$body_file" -w '%{http_code}' -H "X-API-Key: $TOKEN" "$REPO_URL/$slug")"
  if [ "${code:0:1}" != "2" ]; then
    echo "! $slug — fetch failed (HTTP $code), skipping" >&2
    rm -f "$body_file"; continue
  fi

  # Reproduce the server's render_skill_md: YAML frontmatter (name/description, newlines→space,
  # quotes escaped) + trimmed body — byte-for-byte what the managed sandbox hydrates.
  rendered="$(jq -r '
    "---\nname: \"\(.name | gsub("\n";" ") | gsub("\"";"\\\""))\"\n" +
    "description: \"\(.description | gsub("\n";" ") | gsub("\"";"\\\""))\"\n---\n\n" +
    (.body | sub("^\\s+";"") | sub("\\s+$";"")) + "\n"' "$body_file")"
  rm -f "$body_file"

  if [ "$DRY_RUN" = "1" ]; then
    echo "would write $rel ($(printf '%s' "$rendered" | wc -l | tr -d ' ') lines)"
  else
    mkdir -p "$dest_dir"
    printf '%s' "$rendered" > "$dest"
    echo "✓ wrote $rel"
  fi
  wrote=$((wrote + 1))
done

echo ""
if [ "$DRY_RUN" = "1" ]; then
  echo "dry run — $wrote skill(s) would be written, $skipped skipped."
else
  echo "done — $wrote skill(s) written to .claude/skills, $skipped skipped."
  echo "Your local Claude Code will auto-load them next session. (Don't commit pulled skills that"
  echo "duplicate the workspace catalog — they're regenerable; keep only hand-authored ones in git.)"
fi
