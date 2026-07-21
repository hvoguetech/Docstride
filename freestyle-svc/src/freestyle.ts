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
import { config } from "./config.js";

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
  `export DEBIAN_FRONTEND=noninteractive`,
  `(apt-get update && apt-get install -y --no-install-recommends build-essential git curl wget ca-certificates gnupg jq ripgrep unzip postgresql-client sqlite3 python3-venv python3-pip openssh-client) || true`,
  `(command -v gh >/dev/null 2>&1) || (curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg && chmod go+r /usr/share/keyrings/githubcli-archive-keyring.gpg && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list && apt-get update && apt-get install -y gh) || true`,
  // pnpm: /usr/local/bin is on the preview login PATH but npm's nvm global prefix is NOT — so
  // install pnpm into the /usr/local prefix (→ /usr/local/bin/pnpm, on PATH). Uses node's npm, no
  // external download. Best-effort.
  `npm install -g --prefix /usr/local pnpm@latest >/dev/null 2>&1 && /usr/local/bin/pnpm --version || true`,
  `(command -v uv >/dev/null 2>&1) || (curl -fsSL https://astral.sh/uv/install.sh | sh) || true`,
  `(npx -y playwright@latest install --with-deps chromium) || true`,
  // Claude Code CLI — makes the VM agent-capable (build from spec inside the preview VM). Download
  // then run with a timeout + /dev/null stdin so the installer can't hang the detached build; copy
  // onto the login PATH. ros skills/hooks are baked separately (build-image.ts).
  `(curl -fsSL https://claude.ai/install.sh -o /tmp/ci.sh && timeout 300 bash /tmp/ci.sh </dev/null && cp "$HOME/.local/bin/claude" /usr/local/bin/claude && chmod 0755 /usr/local/bin/claude) || true`,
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

  // 1. Clone the repo (shallow, fast) into the repo root.
  const cloneUrl = authedUrl(input.repoUrl!, input.gitToken);
  append(`clone ${input.repoUrl} → ${appDir}${plan.subdir ? ` (app: ${plan.subdir})` : ""}`);
  await execChecked(vm, `bash -lc 'rm -rf ${appDir} && git clone --depth 1 ${shq(cloneUrl)} ${appDir}'`, 5 * 60_000, "clone");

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
  if (!input.repoUrl) throw new Error("repoUrl is required");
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
