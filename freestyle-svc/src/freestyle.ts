/**
 * Freestyle preview (atlas #259) — a VM whose mapped domain serves the live app.
 *
 * Two boot paths (atlas #310): PREFERRED — boot from a prebaked snapshot image (FREESTYLE_SNAPSHOT_ID,
 * built by build-image.ts) that already has all runtimes + the full toolchain, so VMs are ready in
 * seconds (snapshots now work on the upgraded plan; verified end-to-end). FALLBACK (no snapshot id)
 * — `vms.create({ with: { node | python | java } })` + install the toolchain at boot:
 *   1. `vms.create({ snapshotId })` OR `vms.create({ with: {…}, persistence })` → a VM with the
 *      runtime (node/npm/git on PATH).
 *   2. `domains.mappings.create({ domain: <id>.style.dev, vmId, vmPort })` → the domain serves :port.
 *   3. In-VM boot via `vm.exec`: clone the repo, inject env (Neon DATABASE_URL), install, and start
 *      the dev server DETACHED on 0.0.0.0:<port>.
 *
 * `vms.create` + the domain map are fast, so `createPreview` awaits those (seconds) and returns the
 * URL; the minutes-long clone/install/dev boot runs in the background, tracked in `boots`.
 * Previews are keyed on the **vmId**.
 *
 * ⚠️ LIVE-ITERATION POINTS: node/next is proven; python/java install+start commands are
 * stack-defaulted + overridable (`startCommand`) and unproven. Private-repo clone auth (`gitToken`)
 * and the promote → GitHub PR bridge are follow-ups.
 */
import { Freestyle } from "freestyle";
import { VmNodeJs } from "@freestyle-sh/with-nodejs";
import { VmPython } from "@freestyle-sh/with-python";
import { VmJava } from "@freestyle-sh/with-java";
import { execSync } from "node:child_process";
import { existsSync } from "node:fs";
import { join, resolve } from "node:path";
import { config } from "./config.js";
import { AGENT_DRIVER_PY } from "./agent-driver.js";

// Greenfield starter templates (atlas #590) are bundled with the service (Dockerfile `COPY starters`).
// In the container cwd is /app → /app/starters; overridable for local runs via STARTERS_DIR.
const STARTERS_DIR = process.env.STARTERS_DIR || resolve(process.cwd(), "starters");

let client: Freestyle | null = null;
function fs(): Freestyle {
  if (!client) client = new Freestyle({ apiKey: config.freestyleApiKey });
  return client;
}

export function freestyleEnabled(): boolean {
  return Boolean(config.freestyleApiKey);
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** Shell single-quote escape. */
function shq(s: string): string {
  return `'${String(s).replace(/'/g, `'\\''`)}'`;
}

/** Embed a token into an https git URL for private clone/push (x-access-token scheme). */
function authedUrl(url: string, token?: string): string {
  if (!token) return url;
  try {
    const u = new URL(url);
    if (u.protocol === "https:") { u.username = "x-access-token"; u.password = token; return u.toString(); }
  } catch { /* not a rewritable URL */ }
  return url;
}

// The detected run recipe (atlas #304), serialized snake_case by the Python RunRecipe model.
// OPTIONAL: absent → the projectType + stack-defaults path below (today's behavior, unchanged).
export interface RunRecipe {
  project_type?: string;
  runtimes?: string[]; // e.g. ["node@20", "python@3.12"]
  subdir?: string;     // monorepo app root the commands run in ("." = repo root)
  package_manager?: string;
  install?: string;
  build?: string;      // optional pre-dev step
  dev?: string;        // long-running dev-server command
  port?: number;
  env?: { required?: string[] };
  database?: { needed?: boolean; provider?: string; migrate?: string };
  confidence?: number;
  notes?: string[];
}

export interface CreatePreviewInput {
  repoUrl?: string;
  // Greenfield scaffold (atlas #590): when no repoUrl, seed the app from a baked starter template
  // in /opt/starters/<starter> (git init + first commit), then boot it like any repo. Mutually
  // exclusive with repoUrl in practice; repoUrl wins if both are set.
  starter?: string; // e.g. "vite-react-supabase"
  projectType?: string; // "nextjs" | "node" | "python" | "java-spring-boot"
  runRecipe?: RunRecipe; // #305: when present, drives runtimes/subdir/install/build/dev/port/migrate
  env?: Record<string, string>;
  brief?: string;
  runId?: string;
  name?: string;
  installCommand?: string;
  startCommand?: string;
  devPort?: number;
  gitToken?: string;
}

// The effective boot plan — resolved from the recipe when present, else stack defaults.
interface EffectivePlan {
  withRuntimes: Record<string, unknown>;
  install: string;
  build?: string;
  dev: string;
  port: number;
  subdir: string; // "" = repo root
  migrate?: string;
}

export interface PreviewResult {
  id: string; // == vmId (the preview handle)
  previewUrl: string;
  vmId: string;
}

type BootState = "provisioning" | "ready" | "failed";
interface BootStatus {
  id: string;
  vmId: string;
  state: BootState;
  domain: string;
  devPort: number;
  log: string;
  error?: string;
}
const boots = new Map<string, BootStatus>();

/** Per-stack install/dev defaults (overridable per request). */
function stackDefaults(projectType?: string): { install: string; start: string; port: number } {
  switch ((projectType || "nextjs").toLowerCase()) {
    case "python":
      return { install: "pip install -r requirements.txt", start: "python -m uvicorn app.main:app --host 0.0.0.0 --port 3000", port: 3000 };
    case "java-spring-boot":
      return { install: "./mvnw -q -DskipTests package", start: "./mvnw spring-boot:run", port: 3000 };
    default:
      return { install: "npm install", start: "npm run dev", port: 3000 };
  }
}

/** Runtime builders to declare on the VM per project type. */
function runtimeWith(projectType?: string): Record<string, unknown> {
  switch ((projectType || "nextjs").toLowerCase()) {
    case "python":
      return { python: new VmPython(), node: new VmNodeJs() }; // Python apps often build a JS frontend too
    case "java-spring-boot":
      return { java: new VmJava() };
    default:
      return { node: new VmNodeJs() };
  }
}

/** Runtime builders from a recipe's `runtimes` (["node@20", …]); falls back to project-type map. */
function runtimeFromRecipe(r: RunRecipe): Record<string, unknown> {
  const rts = r.runtimes || [];
  if (rts.length === 0) return runtimeWith(r.project_type);
  const out: Record<string, unknown> = {};
  for (const rt of rts) {
    const [lang, version] = rt.split("@");
    if (lang === "node") out.node = version ? new VmNodeJs({ version }) : new VmNodeJs();
    else if (lang === "python") out.python = new VmPython();
    else if (lang === "java") out.java = new VmJava();
  }
  return Object.keys(out).length ? out : runtimeWith(r.project_type);
}

/**
 * Resolve the effective boot plan. With a recipe, it drives runtimes/subdir/install/build/dev/port/
 * migrate. WITHOUT a recipe, this returns exactly today's values (runtimeWith + stackDefaults +
 * explicit *Command/devPort overrides) — the backward-compatible path.
 */
function resolvePlan(input: CreatePreviewInput): EffectivePlan {
  const r = input.runRecipe;
  if (r) {
    const d = stackDefaults(r.project_type || input.projectType);
    const subdir = r.subdir && r.subdir !== "." ? r.subdir.replace(/^\/+|\/+$/g, "") : "";
    return {
      withRuntimes: runtimeFromRecipe(r),
      install: input.installCommand || r.install || d.install,
      build: r.build || undefined,
      dev: input.startCommand || r.dev || d.start,
      port: input.devPort || r.port || d.port,
      subdir,
      migrate: r.database?.needed ? r.database?.migrate || undefined : undefined,
    };
  }
  const d = stackDefaults(input.projectType);
  return {
    withRuntimes: runtimeWith(input.projectType),
    install: input.installCommand || d.install,
    build: undefined,
    dev: input.startCommand || d.start,
    port: input.devPort || d.port,
    subdir: "",
    migrate: undefined,
  };
}

type VmHandle = {
  exec(o: { command: string; timeoutMs?: number }): Promise<{ stdout?: string | null; stderr?: string | null; statusCode?: number | null }>;
  fs: { writeTextFile(path: string, content: string): Promise<void> };
};

async function execChecked(vm: VmHandle, command: string, timeoutMs: number, label: string): Promise<string> {
  const res = await vm.exec({ command, timeoutMs });
  const code = res.statusCode ?? 0;
  const out = `${res.stdout ?? ""}${res.stderr ?? ""}`;
  if (code !== 0) throw new Error(`step "${label}" failed [exit ${code}]: ${out.slice(-800)}`);
  return out;
}

/** Poll the dev server inside the VM until it answers. */
async function waitForReady(vm: VmHandle, devPort: number, attempts: number): Promise<boolean> {
  for (let i = 0; i < attempts; i++) {
    try {
      const res = await vm.exec({ command: `bash -lc 'curl -s -o /dev/null -w "%{http_code}" http://localhost:${devPort} || true'`, timeoutMs: 10000 });
      const code = `${res.stdout ?? ""}`.trim();
      if (code && code !== "000") return true;
    } catch { /* transient */ }
    await sleep(4000);
  }
  return false;
}

/**
 * Best-effort boot-time toolchain (atlas #310 follow-up) — brings the Freestyle VM up to parity
 * with the E2B `claude-runner` image (pnpm via corepack, gh, postgres-client, build tools, uv,
 * Playwright/Chromium for headless E2E). Snapshots/custom images are gated on this plan, so we
 * install at boot instead; a `/tmp/tools.ready` marker means sticky VMs pay it only once. Fully
 * NON-FATAL (`|| true`) so a hiccup never breaks a node/npm-only preview — the tools are additive.
 * Runs inside the detached boot script, so it never blocks Freestyle's exec HTTP connection.
 */
// The toolchain that brings a Freestyle VM to parity with the E2B claude-runner image. Shared by
// the boot-time prepare (below) and the snapshot builder (build-image.ts) so they never drift.
export const TOOLCHAIN_STEPS: string[] = [
  // $HOME is unset in the VM exec env — set it so installers that write to ~ (claude → ~/.local,
  // bun → ~/.bun) and our `cp "$HOME/…"` steps resolve to /root instead of / (atlas #634). Persists
  // for every step below since they run in one shell.
  `export HOME="\${HOME:-/root}"`,
  `export DEBIAN_FRONTEND=noninteractive`,
  `(apt-get update && apt-get install -y --no-install-recommends build-essential git curl wget ca-certificates gnupg jq ripgrep unzip postgresql-client sqlite3 python3-venv python3-pip openssh-client) || true`,
  `(command -v gh >/dev/null 2>&1) || (curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg && chmod go+r /usr/share/keyrings/githubcli-archive-keyring.gpg && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list && apt-get update && apt-get install -y gh) || true`,
  // pnpm: /usr/local/bin is on the preview login PATH but npm's nvm global prefix is NOT — so
  // install pnpm into the /usr/local prefix (→ /usr/local/bin/pnpm, on PATH). Uses node's npm, no
  // external download. Best-effort.
  `npm install -g --prefix /usr/local pnpm@latest >/dev/null 2>&1 && /usr/local/bin/pnpm --version || true`,
  // yarn (classic) into /usr/local/bin, same reason as pnpm (nvm global prefix isn't on the login PATH).
  `npm install -g --prefix /usr/local yarn@latest >/dev/null 2>&1 && /usr/local/bin/yarn --version || true`,
  // bun (atlas #634 follow-up) — installs to ~/.bun/bin; copy onto the login PATH like claude.
  `(command -v bun >/dev/null 2>&1) || (curl -fsSL https://bun.sh/install | bash && cp "$HOME/.bun/bin/bun" /usr/local/bin/bun && chmod 0755 /usr/local/bin/bun) || true`,
  `(command -v uv >/dev/null 2>&1) || (curl -fsSL https://astral.sh/uv/install.sh | sh) || true`,
  // uv/claude install into ~/.local/bin and rely on ~/.local/bin/env being sourced by .profile — but
  // $HOME is unset even at boot, so that PATH line fails. Copy them to /usr/local/bin (always on the
  // login PATH), same as pnpm/yarn/bun, so they resolve regardless of $HOME (atlas #634).
  `(cp "$HOME/.local/bin/uv" /usr/local/bin/uv 2>/dev/null; cp "$HOME/.local/bin/uvx" /usr/local/bin/uvx 2>/dev/null) || true`,
  `(npx -y playwright@latest install --with-deps chromium) || true`,
  // Claude Code CLI — makes the VM agent-capable (build from spec inside the preview VM). Download
  // then run with a timeout + /dev/null stdin so the installer can't hang the detached build; copy
  // onto the login PATH. ros skills/hooks are baked separately (build-image.ts).
  `(curl -fsSL https://claude.ai/install.sh -o /tmp/ci.sh && timeout 600 bash /tmp/ci.sh </dev/null; for p in "$HOME/.local/bin/claude" "$HOME/.claude/local/claude" "$HOME/.claude/bin/claude"; do [ -x "$p" ] && cp "$p" /usr/local/bin/claude && chmod 0755 /usr/local/bin/claude && break; done) || true`,
  // Claude Agent SDK (atlas #478) — the Python harness the in-VM spec-writer driver (agent-driver.ts)
  // imports to run an agentic turn. Best-effort; --break-system-packages for Debian's PEP 668 guard.
  `(python3 -m pip install --break-system-packages -q claude-agent-sdk || python3 -m pip install -q claude-agent-sdk) || true`,
];

function toolchainPrepareScript(): string {
  return [
    `if [ ! -f /tmp/tools.ready ]; then {`,
    ...TOOLCHAIN_STEPS.map((s) => `  ${s}`),
    `  touch /tmp/tools.ready`,
    `} > /tmp/prepare.log 2>&1 || true; fi`,
  ].join("\n");
}

/**
 * Background boot: clone (short exec) → inject env → launch a DETACHED boot script that does
 * prepare-tools THEN install THEN dev, then poll the dev port. Long steps run detached (a
 * multi-minute *blocking* exec drops Freestyle's exec HTTP connection → "fetch failed"), so the
 * only execs are short: clone, launch, and readiness polls.
 */
async function bootApp(vm: VmHandle, id: string, input: CreatePreviewInput, appDir: string, plan: EffectivePlan, skipPrepare: boolean): Promise<void> {
  const status = boots.get(id)!;
  const append = (line: string) => { status.log = `${status.log}${status.log ? "\n" : ""}${line}`.slice(-8000); };
  const devPort = plan.port;
  const workdir = plan.subdir ? `${appDir}/${plan.subdir}` : appDir; // monorepo app root

  // 1. Populate the repo root: clone an existing repo, OR scaffold from a baked starter (atlas #590).
  if (input.repoUrl) {
    const cloneUrl = authedUrl(input.repoUrl, input.gitToken);
    append(`clone ${input.repoUrl} → ${appDir}${plan.subdir ? ` (app: ${plan.subdir})` : ""}`);
    await execChecked(vm, `bash -lc 'rm -rf ${appDir} && git clone --depth 1 ${shq(cloneUrl)} ${appDir}'`, 5 * 60_000, "clone");
  } else {
    // Greenfield: upload the starter bundled with THIS service (Dockerfile `COPY starters`) into the
    // VM and extract it into appDir, then `git init` + first commit so promote/commit-push and the
    // in-VM agent (which stages/commits diffs) work exactly as on the repo path. Decoupled from the
    // Freestyle snapshot — updating a starter is a service redeploy, not a full-image rebuild.
    const safe = (input.starter || "").replace(/[^a-zA-Z0-9_-]/g, "");
    const srcDir = safe ? join(STARTERS_DIR, safe) : "";
    if (!safe || !existsSync(srcDir)) throw new Error(`starter not bundled: ${input.starter}`);
    append(`scaffold from bundled starter '${safe}' → ${appDir}`);
    // Tar the starter here, ship it as base64, extract in the VM (strip the top-level <safe>/ dir).
    const tarB64 = execSync(`tar czf - -C ${shq(STARTERS_DIR)} ${shq(safe)}`,
      { maxBuffer: 64 * 1024 * 1024 }).toString("base64");
    await vm.fs.writeTextFile(`/tmp/starter.tar.gz.b64`, tarB64);
    const scaffold =
      `set -e\n` +
      `rm -rf ${appDir}\nmkdir -p ${appDir}\n` +
      `base64 -d /tmp/starter.tar.gz.b64 | tar xzf - -C ${appDir} --strip-components=1\n` +
      `cd ${appDir}\n` +
      `git init -q\n` +
      `git config user.email "preview@freestyle.local"\ngit config user.name "Atlas Preview"\n` +
      `git add -A\ngit commit -q -m "scaffold: ${safe}" || true\n`;
    await vm.fs.writeTextFile(`/tmp/scaffold.sh`, scaffold);
    await execChecked(vm, `bash -lc 'bash /tmp/scaffold.sh'`, 2 * 60_000, "scaffold");
  }

  // 2. Inject env → .env + .env.local in the app dir (Next reads .env.local; most tools read .env).
  const env = input.env || {};
  const keys = Object.keys(env);
  if (keys.length) {
    const dotenv = keys.map((k) => `${k}=${env[k]}`).join("\n") + "\n";
    await vm.fs.writeTextFile(`${workdir}/.env`, dotenv);
    await vm.fs.writeTextFile(`${workdir}/.env.local`, dotenv);
    append(`injected env: ${keys.join(", ")}`);
  }

  // 3. Write a boot script (install → [build] → [migrate] → dev) and launch it DETACHED. Long steps
  //    run detached (a multi-minute *blocking* exec drops Freestyle's exec connection → "fetch
  //    failed"); the only execs are short (clone, launch, readiness polls). Markers → /tmp/boot.state.
  const exportLines = ["export HOST=0.0.0.0", `export PORT=${devPort}`, "export BROWSER=none", "export CI=1",
    ...keys.map((k) => `export ${k}=${shq(env[k])}`)].join("\n");
  const steps: string[] = [];
  // Prepare the toolchain first (best-effort; a marker makes sticky VMs pay it once) — UNLESS we
  // booted from a prebaked snapshot image, which already has the toolchain.
  if (!skipPrepare) {
    steps.push(`echo preparing > /tmp/boot.state`, toolchainPrepareScript());
  }
  steps.push(
    `echo installing > /tmp/boot.state`,
    `${plan.install} > /tmp/install.log 2>&1 || { echo install-failed > /tmp/boot.state; exit 1; }`,
  );
  if (plan.build) steps.push(
    `echo building > /tmp/boot.state`,
    `${plan.build} > /tmp/build.log 2>&1 || { echo build-failed > /tmp/boot.state; exit 1; }`);
  if (plan.migrate) steps.push(
    `echo migrating > /tmp/boot.state`,
    // Non-fatal: without a wired DB (P2) migrations may not run yet; log and continue to the dev server.
    `${plan.migrate} > /tmp/migrate.log 2>&1 || echo "migrate skipped/failed (continuing)" >> /tmp/migrate.log`);
  steps.push(`echo starting-dev > /tmp/boot.state`, `exec ${plan.dev} > /tmp/devserver.log 2>&1`);
  const bootScript =
    `#!/usr/bin/env bash\n` +
    `cd ${workdir} || { echo "no appdir" > /tmp/boot.state; exit 1; }\n` +
    `${exportLines}\n` +
    `${steps.join("\n")}\n`;
  await vm.fs.writeTextFile(`/tmp/boot.sh`, bootScript);
  await vm.exec({ command: `bash -lc 'setsid nohup bash /tmp/boot.sh >/tmp/boot.out 2>&1 </dev/null & echo launched'`, timeoutMs: 20000 });
  append(`boot launched: ${plan.install}${plan.build ? ` → ${plan.build}` : ""}${plan.migrate ? ` → ${plan.migrate}` : ""} → ${plan.dev}`);

  // 4. Poll the dev port over a long window (covers the first-boot toolchain prepare + install +
  //    first compile; sticky VMs skip prepare on later boots so this is only hit once).
  const ready = await waitForReady(vm, devPort, 200); // 200 × 4s ≈ 13 min
  if (ready) {
    status.state = "ready";
    append(`dev server is answering — live at https://${status.domain}`);
  } else {
    status.state = "failed";
    const diag = await vm.exec({
      command: `bash -lc 'echo "state=$(cat /tmp/boot.state 2>/dev/null)"; for f in prepare install build migrate devserver; do echo "--- $f.log ---"; tail -15 /tmp/$f.log 2>/dev/null; done'`,
      timeoutMs: 10000,
    }).catch(() => ({ stdout: "" }));
    status.error = `dev server did not answer on :${devPort}`;
    append(`FAILED. ${(diag.stdout ?? "").slice(-2500)}`);
  }
}

/**
 * Provision a preview: create a VM with the declared runtime, map its domain, and boot the app in
 * the background. Awaits the (fast) VM create + domain map; returns the URL before the app is built.
 */
export async function createPreview(input: CreatePreviewInput): Promise<PreviewResult> {
  if (!input.repoUrl && !input.starter) throw new Error("repoUrl or starter is required");
  const plan = resolvePlan(input);       // recipe-driven, or today's defaults when no recipe
  const appDir = config.appDir;

  const persistence =
    config.persistence === "persistent" ? { type: "persistent" as const }
    : config.persistence === "ephemeral" ? { type: "ephemeral" as const }
    : { type: "sticky" as const, priority: config.stickyPriority };

  // 1. Create the VM. Prefer a prebaked snapshot image (toolchain already inside → fast boot, no
  //    boot-time prepare); fall back to declaring runtimes + installing the toolchain at boot.
  const fromSnapshot = Boolean(config.snapshotId);
  const createOpts: any = fromSnapshot
    ? { snapshotId: config.snapshotId, persistence, idleTimeoutSeconds: config.idleTimeoutSeconds }
    : { with: plan.withRuntimes, persistence, idleTimeoutSeconds: config.idleTimeoutSeconds };
  const res: any = await fs().vms.create(createOpts);
  const vm: VmHandle = res.vm;
  const vmId: string = res.vmId;

  // 2. Map a stable .style.dev domain to the dev port.
  const domain = `preview-${vmId}.style.dev`;
  await fs().domains.mappings.create({ domain, vmId, vmPort: plan.port });

  const label = input.runRecipe?.project_type || input.projectType || "nextjs";
  boots.set(vmId, {
    id: vmId, vmId, state: "provisioning", domain, devPort: plan.port,
    log: `provisioning ${label} preview (install: ${plan.install}; dev: ${plan.dev}${plan.subdir ? `; app: ${plan.subdir}` : ""})`,
  });

  // 3. Boot the app in the background (clone/install/dev is minutes-long). Skip toolchain prepare
  //    when booting from a snapshot image (it's already baked in).
  bootApp(vm, vmId, input, appDir, plan, fromSnapshot).catch((err) => {
    const s = boots.get(vmId);
    if (s) { s.state = "failed"; s.error = (err as Error).message; s.log = `${s.log}\nBOOT FAILED: ${(err as Error).message}`.slice(-8000); }
  });

  return { id: vmId, previewUrl: `https://${domain}`, vmId };
}

/** Report provisioning progress for a preview. */
export function getStatus(id: string): BootStatus | null {
  return boots.get(id) ?? null;
}

/**
 * Is a previously-provisioned VM still usable? (#308 warm-VM reuse). Sticky VMs suspend on idle but
 * resume on access, so "exists" == reusable; its domain (preview-<vmId>.style.dev) still serves. A
 * gone/deleted VM throws → not alive → the caller re-provisions.
 */
export async function vmAlive(vmId: string): Promise<{ alive: boolean; previewUrl: string }> {
  try {
    await fs().vms.get({ vmId });
    return { alive: true, previewUrl: `https://preview-${vmId}.style.dev` };
  } catch {
    return { alive: false, previewUrl: "" };
  }
}

/** Commit + push the working tree from a preview VM to a branch (the promote gate). */
export async function commitPush(id: string, opts: { branch: string; message: string; gitToken?: string }): Promise<{ pushed: boolean; branch: string; log: string }> {
  const status = boots.get(id);
  const vmId = status?.vmId ?? id;
  const { vm } = await fs().vms.get({ vmId });
  const handle = vm as unknown as VmHandle;
  const appDir = config.appDir;

  // With a (fresh) token, re-point origin at the authenticated URL so `git push` reaches GitHub
  // (the clone token may have expired; installation tokens live ~1h). Read origin, strip any stale
  // creds, re-embed the token in JS (no fragile in-shell sed).
  if (opts.gitToken) {
    const cur = await handle.exec({ command: `git -C ${appDir} remote get-url origin`, timeoutMs: 15000 });
    const originUrl = `${cur.stdout ?? ""}`.trim();
    if (originUrl) {
      const clean = originUrl.replace(/https:\/\/[^@/]*@/, "https://");
      const authed = authedUrl(clean, opts.gitToken);
      await execChecked(handle, `git -C ${appDir} remote set-url origin ${shq(authed)}`, 15000, "set-remote");
    }
  }

  const script =
    `bash -lc 'cd ${appDir} && ` +
    `git config user.email "preview@freestyle.local" && ` +
    `git config user.name "Freestyle Preview" && ` +
    `git checkout -B ${shq(opts.branch)} && ` +
    `git add -A && ` +
    `(git commit -m ${shq(opts.message)} || echo nothing-to-commit) && ` +
    `git push -u origin ${shq(opts.branch)} --force'`;
  const out = await execChecked(handle, script, 5 * 60_000, "commit-push");
  return { pushed: true, branch: opts.branch, log: out.slice(-2000) };
}

/** Tear down a preview VM. */
export async function teardownPreview(id: string): Promise<void> {
  const status = boots.get(id);
  const vmId = status?.vmId ?? id;
  boots.delete(id);
  await fs().vms.delete({ vmId });
}

// ── One-shot command runner (atlas #332 — migration Transfer/Codemod/Deploy) ─────────────────

export interface RunCommandsInput {
  repoUrl: string;
  commands: string[];
  env?: Record<string, string>;
  gitToken?: string;
  subdir?: string;
  timeoutMsPerCommand?: number;
}
export interface CommandResult { command: string; stdout: string; stderr: string; exitCode: number; }
export interface RunCommandsResult { ok: boolean; vmId: string; results: CommandResult[]; }

/**
 * Run an ordered command list in a fresh EPHEMERAL VM against a cloned repo, returning each
 * command's {stdout, stderr, exitCode}. Unlike the preview path (which starts a long-running dev
 * server), this is a one-shot job for the migration stages (e.g. `supabase link` / `db push` /
 * `functions deploy`). Each command is its OWN short exec — a single multi-minute *blocking* exec
 * drops Freestyle's HTTP connection, so we never run one giant script. Stops at the first non-zero
 * exit and always tears the VM down.
 */
export async function runCommands(input: RunCommandsInput): Promise<RunCommandsResult> {
  if (!input.repoUrl) throw new Error("repoUrl is required");
  if (!input.commands?.length) throw new Error("commands is required and non-empty");
  const appDir = config.appDir;
  const perTimeout = input.timeoutMsPerCommand ?? 5 * 60_000;
  const subdir = input.subdir ? input.subdir.replace(/^\/+|\/+$/g, "") : "";
  const workdir = subdir ? `${appDir}/${subdir}` : appDir;

  // Prefer the prebaked snapshot (toolchain + postgres-client already inside); else a node VM.
  const persistence = { type: "ephemeral" as const };
  const createOpts: any = config.snapshotId
    ? { snapshotId: config.snapshotId, persistence, idleTimeoutSeconds: config.idleTimeoutSeconds }
    : { with: { node: new VmNodeJs() }, persistence, idleTimeoutSeconds: config.idleTimeoutSeconds };
  const res: any = await fs().vms.create(createOpts);
  const vm: VmHandle = res.vm;
  const vmId: string = res.vmId;

  const results: CommandResult[] = [];
  const cap = (s: string | null | undefined) => `${s ?? ""}`.slice(-4000);
  try {
    // 1. Clone (its own script file → no nested-quote escaping of the authed URL).
    const cloneScript =
      `set -e\nrm -rf ${appDir}\ngit clone --depth 1 ${shq(authedUrl(input.repoUrl, input.gitToken))} ${appDir}\n`;
    await vm.fs.writeTextFile(`/tmp/mig-clone.sh`, cloneScript);
    let cloneR: { stdout?: string | null; stderr?: string | null; statusCode?: number | null };
    try {
      cloneR = await vm.exec({ command: `bash -lc 'bash /tmp/mig-clone.sh'`, timeoutMs: 5 * 60_000 });
    } catch (e) {
      // exec itself threw (timeout / dropped connection) — record it, don't lose the run.
      results.push({ command: "git clone", stdout: "", stderr: `exec error: ${(e as Error).message}`, exitCode: 1 });
      return { ok: false, vmId, results };
    }
    results.push({ command: "git clone", stdout: cap(cloneR.stdout), stderr: cap(cloneR.stderr), exitCode: cloneR.statusCode ?? 0 });
    if ((cloneR.statusCode ?? 0) !== 0) return { ok: false, vmId, results };

    // 2. Inject env as sourced export lines (robust for values with spaces/special chars).
    const env = input.env || {};
    const envKeys = Object.keys(env);
    if (envKeys.length) {
      const envFile = envKeys.map((k) => `export ${k}=${shq(env[k])}`).join("\n") + "\n";
      await vm.fs.writeTextFile(`/tmp/mig.env`, envFile);
    }

    // 3. Each command → its own script (source env, cd workdir), run as a short exec.
    for (const command of input.commands) {
      const script = `set -e\ncd ${workdir}\n[ -f /tmp/mig.env ] && . /tmp/mig.env\n${command}\n`;
      await vm.fs.writeTextFile(`/tmp/mig-cmd.sh`, script);
      let cr: CommandResult;
      try {
        const r = await vm.exec({ command: `bash -lc 'bash /tmp/mig-cmd.sh'`, timeoutMs: perTimeout });
        cr = { command, stdout: cap(r.stdout), stderr: cap(r.stderr), exitCode: r.statusCode ?? 0 };
      } catch (e) {
        // exec threw mid-command — capture it as a failed step (don't drop the partial results).
        cr = { command, stdout: "", stderr: `exec error: ${(e as Error).message}`, exitCode: 1 };
      }
      results.push(cr);
      if (cr.exitCode !== 0) return { ok: false, vmId, results };
    }
    return { ok: true, vmId, results };
  } finally {
    try { await fs().vms.delete({ vmId }); } catch { /* best-effort teardown */ }
  }
}

// ── Agentic spec-writer turn (atlas #478 — Freestyle agent foundation) ─────────────────────────
//
// Run ONE spec-writer turn via the Claude Agent SDK INSIDE the VM (where the repo checkout + tools
// live): create/reuse a VM from the prebaked snapshot, clone the repo at the pinned ref, upload the
// driver (agent-driver.ts) + run-config, launch it DETACHED (a multi-minute blocking exec drops
// Freestyle's exec connection), poll for the done marker, and return the driver's JSON result. This
// is the Freestyle replacement for the E2B `claude -p` agent path for spec runs (full E2B removal is
// tracked separately). Synchronous (one turn); live streaming + resume come in later phases.

export interface AgentRunInput {
  runId?: string;
  reuseVmId?: string;                       // #308 warm-VM reuse — run in this VM if still alive
  sessionId?: string;                       // resume this SDK session (multi-turn chat; same VM only)
  repoUrl?: string;                         // cloned as the SDK cwd (skipped when reusing a warm VM)
  gitToken?: string;
  ref?: string;                             // pin the checkout to a commit/branch/spec-revision
  subdir?: string;
  // Additional repos to clone + scan for grounding (atlas #502) — checked out under /tmp/scan-repos/
  // and their paths appended to the system prompt so the agent Read/Grep/Globs across them.
  extraRepos?: { repoUrl: string; gitToken?: string; ref?: string; label?: string }[];
  systemPrompt: string;                     // atlas-emitted CLAUDE.md (injected, isolated)
  userPrompt: string;
  model?: string;
  anthropicApiKey: string;
  anthropicBaseUrl?: string;                // route the VM's LLM calls via the spend proxy (atlas #496)
  allowedTools?: string[];
  executeAllow?: string[];                  // tool names the read-only hook may run (atlas #506 connectors)
  mcpServers?: Record<string, unknown>;     // atlas `ros` MCP / tracker MCP configs (remote http)
  maxTurns?: number;
  keepWarm?: boolean;                       // don't tear the VM down (session reuse); default false
  timeoutMs?: number;
  // Skills for THIS run (atlas #634). ``skills`` = ALL active workspace skills (the AVAILABLE set):
  // each { slug, name?, description?, skillMd } is written to <slug>/SKILL.md AND listed as a
  // name+description catalog in the prompt, so the agent auto-selects one and Reads its SKILL.md on
  // demand (Claude-parity progressive disclosure). ``forcedSkillSlugs`` = the chat-selected ones,
  // injected in full ("apply these").
  skills?: { slug: string; name?: string; description?: string; skillMd: string }[];
  forcedSkillSlugs?: string[];
}
export interface AgentRunResult {
  ok: boolean;
  vmId: string;                             // returned so the caller can warm-reuse it next turn
  sessionId?: string;                       // the SDK session id — pass back as `sessionId` to resume
  spec: string;
  plan?: unknown;                           // agent-native: a proposed epic+stories (propose_plan), or null
  frames: unknown[];
  error?: string | null;
}

// Writes chat/workspace skills into the VM's ~/.claude/skills as <slug>/SKILL.md (atlas #634). Run
// in-VM as `python3 /tmp/install_skills.py /tmp/skills.json`; the SDK/CLI then discovers them.
export const INSTALL_SKILLS_PY = String.raw`import json, os, re, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception:
    data = {}
base = os.path.expanduser("~/.claude/skills")
os.makedirs(base, exist_ok=True)
n = 0
for slug, md in (data or {}).items():
    s = re.sub(r"[^a-zA-Z0-9_-]", "", str(slug))[:80]
    if not s or not md:
        continue
    os.makedirs(os.path.join(base, s), exist_ok=True)
    with open(os.path.join(base, s, "SKILL.md"), "w") as f:
        f.write(str(md))
    n += 1
print("installed skills:", n, "total:", len(os.listdir(base)))
`;

/** Best-effort: write the run's skills into the VM's ~/.claude/skills so the agent can use them
 *  (atlas #634). Never throws — a skill-write failure must not kill the agent turn. */
async function installSkills(vm: VmHandle, skills?: { slug: string; skillMd: string }[]): Promise<void> {
  const valid = (skills ?? []).filter((s) => s && s.slug && s.skillMd);
  if (!valid.length) return;
  const map: Record<string, string> = {};
  for (const s of valid) map[s.slug] = s.skillMd;
  try {
    await vm.fs.writeTextFile(`/tmp/skills.json`, JSON.stringify(map));
    await vm.fs.writeTextFile(`/tmp/install_skills.py`, INSTALL_SKILLS_PY);
    await vm.exec({ command: `bash -lc 'python3 /tmp/install_skills.py /tmp/skills.json'`, timeoutMs: 30000 });
  } catch { /* best-effort */ }
}

export async function runAgentTurn(input: AgentRunInput): Promise<AgentRunResult> {
  if (!input.userPrompt) throw new Error("userPrompt is required");
  if (!input.anthropicApiKey) throw new Error("anthropicApiKey is required");
  const appDir = config.appDir;
  const subdir = input.subdir ? input.subdir.replace(/^\/+|\/+$/g, "") : "";
  const workdir = subdir ? `${appDir}/${subdir}` : appDir;

  // Reuse a warm VM when asked + still alive (#308); otherwise create one from the snapshot.
  let vm: VmHandle | null = null;
  let vmId = "";
  let reused = false;
  if (input.reuseVmId) {
    try {
      const g: any = await fs().vms.get({ vmId: input.reuseVmId });
      vm = g.vm as VmHandle; vmId = input.reuseVmId; reused = true;
    } catch { /* gone → create a fresh one below */ }
  }
  if (!vm) {
    const persistence = input.keepWarm
      ? { type: "sticky" as const, priority: config.stickyPriority }
      : { type: "ephemeral" as const };
    const createOpts: any = config.snapshotId
      ? { snapshotId: config.snapshotId, persistence, idleTimeoutSeconds: config.idleTimeoutSeconds }
      : { with: { node: new VmNodeJs(), python: new VmPython() }, persistence, idleTimeoutSeconds: config.idleTimeoutSeconds };
    const res: any = await fs().vms.create(createOpts);
    vm = res.vm as VmHandle; vmId = res.vmId;
  }

  const resultPath = `/tmp/agent-result.json`;
  try {
    // 1. Clone the repo at the pinned ref (skip when reusing a VM that already has it).
    if (input.repoUrl && !reused) {
      const checkout = input.ref ? `git -C ${appDir} checkout ${shq(input.ref)}\n` : "";
      const cloneScript =
        `set -e\nrm -rf ${appDir}\n` +
        `git clone ${shq(authedUrl(input.repoUrl, input.gitToken))} ${appDir}\n${checkout}`;
      await vm.fs.writeTextFile(`/tmp/agent-clone.sh`, cloneScript);
      await execChecked(vm, `bash -lc 'bash /tmp/agent-clone.sh'`, 5 * 60_000, "clone");
    }

    // 1b. Clone additional scan repos (atlas #502) under /tmp/scan-repos/<safe>, so the agent can
    //     Read/Grep/Glob ACROSS repos. Idempotent (skip when already present) so a warm VM picks up
    //     a newly-attached repo. Best-effort per repo — a clone failure never kills the turn. We
    //     append the concrete in-VM paths to the system prompt (atlas names the repos; we place them).
    const SCAN_ROOT = "/tmp/scan-repos";
    const scanMounts: { label: string; path: string }[] = [];
    for (const er of input.extraRepos ?? []) {
      if (!er?.repoUrl) continue;
      const safe = (er.label || er.repoUrl).replace(/[^a-zA-Z0-9._-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80) || "repo";
      const dir = `${SCAN_ROOT}/${safe}`;
      scanMounts.push({ label: er.label || safe, path: dir });
      const present: any = await vm
        .exec({ command: `bash -lc 'test -d ${dir}/.git && echo yes || true'`, timeoutMs: 15000 })
        .catch(() => ({ stdout: "" }));
      if (`${present.stdout ?? ""}`.includes("yes")) continue; // already cloned on this (warm) VM
      const depth = er.ref ? "" : "--depth 1 ";
      const checkout = er.ref ? `git -C ${dir} checkout ${shq(er.ref)} || true\n` : "";
      const scanClone =
        `set -e\nmkdir -p ${SCAN_ROOT}\nrm -rf ${dir}\n` +
        `git clone ${depth}${shq(authedUrl(er.repoUrl, er.gitToken))} ${dir}\n${checkout}`;
      await vm.fs.writeTextFile(`/tmp/scan-clone.sh`, scanClone);
      try {
        await execChecked(vm, `bash -lc 'bash /tmp/scan-clone.sh'`, 5 * 60_000, `scan-clone ${safe}`);
      } catch { /* best-effort — skip a repo that won't clone */ }
    }
    let systemPrompt = input.systemPrompt;
    if (scanMounts.length) {
      const lines = scanMounts.map((m) => `- ${m.label} → ${m.path}`).join("\n");
      systemPrompt +=
        `\n\n## Additional repositories to scan (read-only, atlas #502)\n` +
        `Besides the repo at your working directory, these repos are checked out locally for ` +
        `grounding. To search them, pass the repo's path to Grep/Glob (their \`path\` argument) or ` +
        `Read files by absolute path:\n${lines}\n`;
    }

    // Ensure the SDK's working directory exists even when no repo was cloned into it — a repo-less
    // agent turn (e.g. the connector agent, atlas #506) otherwise fails with "Working directory does
    // not exist". Idempotent; a no-op when a clone already populated it.
    await execChecked(vm, `bash -lc 'mkdir -p ${shq(workdir)}'`, 30_000, "mkdir-workdir");

    // 1c. Skills (atlas #634): write them to ~/.claude/skills (for the `claude -p` CLI path) AND —
    //     because the SDK driver runs isolated (setting_sources=[]) so it does NOT auto-load
    //     ~/.claude/skills — inject them into the system prompt so the SDK agent actually uses them.
    await installSkills(vm, input.skills);
    const _skills = (input.skills ?? []).filter((s) => s && s.slug && s.skillMd);
    if (_skills.length) {
      const forced = new Set(input.forcedSkillSlugs ?? []);
      const nameOf = (s: { slug: string; name?: string }) => s.name || s.slug;
      const descOf = (s: { description?: string }) => (s.description || "").replace(/\s+/g, " ").slice(0, 240);
      // Catalog = every available skill (name + description + where to read it). Lightweight, so the
      // agent self-selects and Reads the full SKILL.md only when a task matches (progressive disclosure).
      const catalog = _skills
        .map((s) => `- **${nameOf(s)}** (\`${s.slug}\`): ${descOf(s)} — read \`/root/.claude/skills/${s.slug}/SKILL.md\` and follow it when it applies.`)
        .join("\n");
      let section =
        `\n\n## Skills (atlas #634)\n` +
        `When your task matches one of these skills, READ its SKILL.md and follow it — that is how you use a skill.\n\n` +
        `Available skills:\n${catalog}`;
      // Forced = chat-selected → inject in full so the agent definitely applies them this run.
      const forcedItems = _skills.filter((s) => forced.has(s.slug));
      if (forcedItems.length) {
        const bodies = forcedItems.slice(0, 8)
          .map((s) => `### ${nameOf(s)} (${s.slug})\n${s.skillMd.slice(0, 2400)}`).join("\n\n");
        section += `\n\nThe user explicitly selected these skills for this task — apply them:\n\n${bodies}`;
      }
      systemPrompt += section;
    }

    // 2. Upload the driver + the run-config (secrets go in the config file, not the argv/log).
    await vm.fs.writeTextFile(`/tmp/agent_driver.py`, AGENT_DRIVER_PY);
    const cfg = {
      user_prompt: input.userPrompt,
      system_prompt: systemPrompt,
      model: input.model ?? null,
      anthropic_api_key: input.anthropicApiKey,
      anthropic_base_url: input.anthropicBaseUrl ?? null,   // spend-proxy base_url (atlas #496)
      allowed_tools: input.allowedTools ?? null,
      execute_allow: input.executeAllow ?? null,
      mcp_servers: input.mcpServers ?? {},
      cwd: workdir,
      max_turns: input.maxTurns ?? 12,
      resume: input.sessionId ?? null,      // continue the prior session (same warm VM)
      result_path: resultPath,
    };
    await vm.fs.writeTextFile(`/tmp/agent-config.json`, JSON.stringify(cfg));

    // 3. Launch the driver DETACHED + poll for completion (mirrors the boot/toolchain pattern —
    //    a long blocking exec would drop Freestyle's exec HTTP connection).
    await vm.exec({
      command:
        `bash -lc 'rm -f ${resultPath} /tmp/agent.done; ` +
        `setsid nohup bash -lc "python3 /tmp/agent_driver.py /tmp/agent-config.json; touch /tmp/agent.done" ` +
        `>/tmp/agent.out 2>&1 </dev/null & echo launched'`,
      timeoutMs: 20000,
    });

    const deadline = input.timeoutMs ?? 10 * 60_000;
    const t0 = Date.now();
    let done = false;
    while (Date.now() - t0 < deadline) {
      await sleep(4000);
      const r: any = await vm
        .exec({ command: `bash -lc 'test -f /tmp/agent.done && echo DONE || true'`, timeoutMs: 15000 })
        .catch(() => ({ stdout: "" }));
      if (`${r.stdout ?? ""}`.includes("DONE")) { done = true; break; }
    }
    if (!done) return { ok: false, vmId, spec: "", frames: [], error: "agent run timed out" };

    const rr: any = await vm.exec({
      command: `bash -lc 'cat ${resultPath} 2>/dev/null || echo {}'`,
      timeoutMs: 30000,
    });
    let parsed: any = {};
    try {
      parsed = JSON.parse(`${rr.stdout ?? ""}`.trim() || "{}");
    } catch {
      // Result unreadable — surface the tail of the driver's stdout for debugging.
      const diag: any = await vm
        .exec({ command: `bash -lc 'tail -30 /tmp/agent.out 2>/dev/null'`, timeoutMs: 15000 })
        .catch(() => ({ stdout: "" }));
      parsed = { ok: false, error: "unparseable agent result", diag: `${diag.stdout ?? ""}`.slice(-2000) };
    }
    return {
      ok: !!parsed.ok,
      vmId,
      sessionId: parsed.session_id ?? input.sessionId ?? undefined,
      spec: parsed.spec ?? "",
      plan: parsed.plan ?? null,
      frames: parsed.frames ?? [],
      error: parsed.error ?? null,
    };
  } finally {
    if (!input.keepWarm) {
      try { await fs().vms.delete({ vmId }); } catch { /* best-effort teardown */ }
    }
  }
}
