# ROS retheme — status & follow-up plan

Applying the shared **ROS "AI Agent Platform"** design system to the atlas web app
(`apps/web`, revora.dev). Reference design system lives in the sibling repo
`agent-studio-frontend` at `apps/web/app/globals.css` (the authoritative ROS class
library) and the original handoff `~/Downloads/ROS - AI Agent Platform.mhtml`.

## Architecture decision — clean tokens, no raw-var shim

ROS's own stylesheet uses a parallel raw CSS-var vocabulary (`--bg-1`, `--line`,
`--r-2xl`, `--sh-panel`, `--s1..12`, `--dur`, `--ease`, `--accent-glow`, …). We are
**NOT** importing that vocabulary or bridging it with a shim. Instead every ROS
class is authored directly against atlas's existing **shadcn token model**:

| ROS raw var | atlas shadcn equivalent |
| --- | --- |
| `--bg-0` / `--bg-1` / `--bg-3` | `bg-background` / `bg-card` / `bg-muted` |
| `--fg-0` / `--fg-2` | `text-foreground` / `text-muted-foreground` |
| `--line` | `border-border` |
| `--accent` / `--accent-glow` | `bg-primary` / `bg-accent` (soft indigo) |
| `--r-*` / `--s*` / `--dur*` | Tailwind `rounded-*` / spacing / `duration-*` |
| `--err` | `--destructive` |

The only tokens shadcn genuinely lacked were added as **first-class** tokens (in
`app/globals.css` `:root` + `.dark`, wired into `tailwind.config.js`):

- `--success` / `--warning` / `--info` (+ `-foreground`) → `bg-success` etc.
- `--shadow-panel` → `shadow-panel` utility (the soft floating-panel shadow)

Benefits: one vocabulary, palette-switch aware (Ocean/Forest/… keep working), dark
mode for free, and no shim to misfire. Cost: re-syncing from the ROS handoff is a
translation step, not a copy-paste.

## Done

- **Base token pass** — `app/globals.css` `:root`/`.dark` remapped to the ROS palette
  (indigo primary, cool tinted canvas `#F4F5F7`, white cards, ROS borders,
  `--radius` 0.5→0.75rem); `Inter → Geist / Geist Mono` in `layout.tsx` +
  `tailwind.config.js`.
- **Tranche 1 · P0** — ROS component-class layer appended to `app/globals.css`
  (`@layer components`): `.panel`, `.t-*` type scale, `.pill-*`/`.chip`/`.typechip`,
  `.segmented`, `.sidenav-item`, `.kbd`, `.tooltip-pop`, `.tbl`/`.tbl-dense`.
  Inert until surfaces opt in.
- **Tranche 1 · P1** — re-skinned shared shadcn primitives so the look cascades with
  no per-screen edits: `progress.tsx` (6px accent), `tooltip.tsx` (inverted dark),
  `badge.tsx` (+ semantic `success`/`warning`/`info` variants, existing names kept),
  `card.tsx` (`CardTitle` 2xl→lg). Button/Tabs deliberately left at current sizing
  to avoid app-wide layout shifts.

## Phase status — SHIPPED to revora.dev except where noted

✅ **P2** app shell → floating panels + `.sidenav-item` · ✅ **P3** assistant shell panels ·
✅ **P5** tables (`components/ui/table.tsx` primitive + all 5 real tables) · ✅ **P6** status
pills (`components/ui/status-pill.tsx`) + the 20 `divide-y` list surfaces · ✅ **P7b**
typography (`.t-*` across 61 app-console screens) · ✅ **P4** Builder panes → panels
(conservative, geometry preserved). The P6/P7 sweeps were done via parallel workflows.

**Intentionally NOT done:** **P7a markdown** — SKIPPED (`lib/render-markdown.ts` markup is
what `DocAnnotationLayer` anchors spec highlights against; `components/ai/response.tsx` is
third-party Streamdown — both risky to re-skin for little gain). **WorkspaceNav → segmented**
— left as indigo underline tabs (11 items; segmented impractical). **Public marketing landing
(`app/page.tsx`), `hero/hero-player.tsx`, `(auth)/login|register`** — kept their bespoke
responsive gradient hero type (excluded from the `.t-*` sweep). **P8 polish** (`.kbd`, native-
`title=` → Tooltip migration) — optional, not done.

Original phase detail (for reference) below.

### P2 — App shell → floating panels  ·  ~2d  ·  risk med  ·  HIGH IMPACT
The signature Revora moment. Convert the authenticated shell to rounded panels
floating on the tinted canvas; apply `.sidenav-item` active states; drop flush
`border-b`/`border-r` dividers; rework `sticky top-0`/`top-16`/`h-[calc(100vh-4rem)]`
math into a padded canvas with gaps.
- `app/(app)/layout.tsx` — shell root (top bar + AppNav rail)
- `components/navigation/main-nav.tsx` — AppNav/RepoNav rails + WorkspaceNav (681 lines)
- `app/(app)/[owner]/[repo]/layout.tsx` — repo shell

### P3 — Secondary shells → panels  ·  ~1d  ·  risk med
- `components/workspace/assistant-shell.tsx` — 2-pane + `w-1` resize handle → two
  floating panels with the handle in the gutter (rework drag/width localStorage geometry)
- `components/workspace/assistant-pane.tsx` — inherits chrome
- workspace layout + `WorkspaceNav` `border-b` tab strip → on-canvas `.segmented`

### P4 — Builder multi-pane  ·  ~2d  ·  risk HIGH  ·  isolated, defer/branch
`app/(app)/builder/page.tsx` (1048 lines): 3-column flex (chats rail / chat pane /
`w-[42%]` artifact canvas with 10-tab Tabs) + `h-14` gradient top bar → separate
floating panels; re-flow overflow/height math + `builder-scope` re-tint.
- `components/builder/builder-library.tsx` — rail

### P5 — Table primitive + 5 real tables  ·  ~1d  ·  risk low
Build missing `components/ui/table.tsx` (`Table`/`TableHeader`/`TableRow`/`TableHead`/
`TableCell` over `.tbl`), then migrate the 5 `<table>` surfaces:
- `app/(app)/fleet/tools/page.tsx`, `app/(app)/[owner]/[repo]/rework/page.tsx`
  (near-parity), `.../docs/workspace-specs-overview.tsx` (token swap),
  `components/workspace/role-permissions-matrix.tsx` (sticky first col — special case),
  `components/governance/decisions-ask.tsx` (dynamic SQL columns — special case)

### P6 — Data-list / grid sweep  ·  ~3.25d  ·  risk med  ·  long tail
~20 bespoke `divide-y` list surfaces (issues, products, team, connections, releases,
labels, groups, fleet/activity, builder runs, …) → `.tbl` look; triage ~39 `grid-cols`
files (leave genuine card grids, convert ~8 pseudo-table grids); add `.tbl-dense` to
high-volume/log screens.

### P7 — Typography adoption + markdown  ·  ~2.75d  ·  risk med  ·  long tail
Adopt `.t-*` across ~68 files hand-rolling `text-2xl/3xl/4xl/5xl font-bold`; add a
shared `PageHeader`; normalize eyebrows to `.t-micro`. Re-theme **both** markdown
renderers: `lib/render-markdown.ts` (rewrite emitted classes / wrap in `.md`) and
`components/ai/response.tsx` (Streamdown) + `markdown-text.tsx`.

### P8 — Polish  ·  ~0.75d  ·  risk low
`.kbd` keycaps; migrate key native `title=` hovers to the (now dark) Tooltip
component; final button/segmented sizing pass.

## Key risks

- **Badge has 71 consumers** — keep variant names stable, change styles only (done in
  P1; the 3 new variants are additive).
- **Builder (P4)** is highest-risk/most isolated — panel gaps/rounding can break inner
  scroll/height + resize. Defer to last or a separate branch; it gates nothing.
- **AssistantShell resize handle** (P3) — persisted width/open geometry easy to break.
- **Long tail (P6/P7)** counts are estimate-fragile; per-screen complexity can push the
  high end.
- **Two markdown renderers** (P7); Streamdown's theme is not fully under our control, so
  `.md` parity there may be partial.
- Full tooltip parity implies migrating ~93 native `title=` sites — scoped out of P8.

## Coverage note

The scan ran 4 lenses; the `ui-primitives` lens failed (structured-output retry cap)
but was covered by the typography/chrome/ROS-delta lens. Dimensions not scanned
(forms/inputs, motion, empty/loading states, dark-mode parity) are excluded from the
estimate and may add scope.
