/**
 * Freestyle preview (atlas #259) — a VM whose mapped domain serves the live app.
 *
 * Uses the `with`-runtime + programmatic path (VALIDATED against this plan; the VmSpec/`.snapshot()`
 * build path returns INTERNAL_ERROR here — snapshots appear gated, like persistent VMs):
 *   1. `vms.create({ with: { node | python | java }, persistence: "sticky" })` → a VM that actually
 *      HAS the runtime (node/npm/git are on PATH at /usr/local/bin).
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

export interface CreatePreviewInput {
  repoUrl?: string;
  projectType?: string; // "nextjs" | "node" | "python" | "java-spring-boot"
  env?: Record<string, string>;
  brief?: string;
  runId?: string;
  name?: string;
  installCommand?: string;
  startCommand?: string;
  devPort?: number;
  gitToken?: string;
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
 * Background boot: clone (short exec) → inject env → launch a DETACHED boot script that does
 * install THEN dev, then poll the dev port. Install/dev run detached (a multi-minute *blocking*
 * exec drops Freestyle's exec HTTP connection → "fetch failed"), so the only execs are short:
 * clone, launch, and readiness polls.
 */
async function bootApp(vm: VmHandle, id: string, input: CreatePreviewInput, appDir: string, devPort: number, install: string, start: string): Promise<void> {
  const status = boots.get(id)!;
  const append = (line: string) => { status.log = `${status.log}${status.log ? "\n" : ""}${line}`.slice(-8000); };

  // 1. Clone the repo (shallow, fast).
  const cloneUrl = authedUrl(input.repoUrl!, input.gitToken);
  append(`clone ${input.repoUrl} → ${appDir}`);
  await execChecked(vm, `bash -lc 'rm -rf ${appDir} && git clone --depth 1 ${shq(cloneUrl)} ${appDir}'`, 5 * 60_000, "clone");

  // 2. Inject env → .env + .env.local (Next reads .env.local; most tools read .env).
  const env = input.env || {};
  const keys = Object.keys(env);
  if (keys.length) {
    const dotenv = keys.map((k) => `${k}=${env[k]}`).join("\n") + "\n";
    await vm.fs.writeTextFile(`${appDir}/.env`, dotenv);
    await vm.fs.writeTextFile(`${appDir}/.env.local`, dotenv);
    append(`injected env: ${keys.join(", ")}`);
  }

  // 3. Write a boot script (install → dev) and launch it DETACHED. Progress markers land in
  //    /tmp/boot.state so we can report where it is; logs in /tmp/{install,devserver}.log.
  const exportLines = ["export HOST=0.0.0.0", `export PORT=${devPort}`, "export BROWSER=none", "export CI=1",
    ...keys.map((k) => `export ${k}=${shq(env[k])}`)].join("\n");
  const bootScript =
    `#!/usr/bin/env bash\n` +
    `cd ${appDir} || { echo "no appdir" > /tmp/boot.state; exit 1; }\n` +
    `${exportLines}\n` +
    `echo installing > /tmp/boot.state\n` +
    `${install} > /tmp/install.log 2>&1 || { echo install-failed > /tmp/boot.state; exit 1; }\n` +
    `echo starting-dev > /tmp/boot.state\n` +
    `exec ${start} > /tmp/devserver.log 2>&1\n`;
  await vm.fs.writeTextFile(`/tmp/boot.sh`, bootScript);
  await vm.exec({ command: `bash -lc 'setsid nohup bash /tmp/boot.sh >/tmp/boot.out 2>&1 </dev/null & echo launched'`, timeoutMs: 20000 });
  append(`boot script launched (install → dev): ${install} → ${start}`);

  // 4. Poll the dev port over a long window (covers install + first compile).
  const ready = await waitForReady(vm, devPort, 130); // 130 × 4s ≈ 8.5 min
  if (ready) {
    status.state = "ready";
    append(`dev server is answering — live at https://${status.domain}`);
  } else {
    status.state = "failed";
    const diag = await vm.exec({
      command: `bash -lc 'echo "state=$(cat /tmp/boot.state 2>/dev/null)"; echo "--- install.log ---"; tail -20 /tmp/install.log 2>/dev/null; echo "--- devserver.log ---"; tail -20 /tmp/devserver.log 2>/dev/null'`,
      timeoutMs: 10000,
    }).catch(() => ({ stdout: "" }));
    status.error = `dev server did not answer on :${devPort}`;
    append(`FAILED. ${(diag.stdout ?? "").slice(-2000)}`);
  }
}

/**
 * Provision a preview: create a VM with the declared runtime, map its domain, and boot the app in
 * the background. Awaits the (fast) VM create + domain map; returns the URL before the app is built.
 */
export async function createPreview(input: CreatePreviewInput): Promise<PreviewResult> {
  if (!input.repoUrl) throw new Error("repoUrl is required");
  const d = stackDefaults(input.projectType);
  const devPort = input.devPort || d.port;
  const install = input.installCommand || d.install;
  const start = input.startCommand || d.start;
  const appDir = config.appDir;

  const persistence =
    config.persistence === "persistent" ? { type: "persistent" as const }
    : config.persistence === "ephemeral" ? { type: "ephemeral" as const }
    : { type: "sticky" as const, priority: config.stickyPriority };

  // 1. Create a VM with the runtime(s) declared (fast — no snapshot build).
  const createOpts: any = { with: runtimeWith(input.projectType), persistence, idleTimeoutSeconds: config.idleTimeoutSeconds };
  const res: any = await fs().vms.create(createOpts);
  const vm: VmHandle = res.vm;
  const vmId: string = res.vmId;

  // 2. Map a stable .style.dev domain to the dev port.
  const domain = `preview-${vmId}.style.dev`;
  await fs().domains.mappings.create({ domain, vmId, vmPort: devPort });

  boots.set(vmId, {
    id: vmId, vmId, state: "provisioning", domain, devPort,
    log: `provisioning ${(input.projectType || "nextjs")} preview (install: ${install}; start: ${start})`,
  });

  // 3. Boot the app in the background (clone/install/dev is minutes-long).
  bootApp(vm, vmId, input, appDir, devPort, install, start).catch((err) => {
    const s = boots.get(vmId);
    if (s) { s.state = "failed"; s.error = (err as Error).message; s.log = `${s.log}\nBOOT FAILED: ${(err as Error).message}`.slice(-8000); }
  });

  return { id: vmId, previewUrl: `https://${domain}`, vmId };
}

/** Report provisioning progress for a preview. */
export function getStatus(id: string): BootStatus | null {
  return boots.get(id) ?? null;
}

/** Commit + push the working tree from a preview VM to a branch (the promote gate). */
export async function commitPush(id: string, opts: { branch: string; message: string }): Promise<{ pushed: boolean; branch: string; log: string }> {
  const status = boots.get(id);
  const vmId = status?.vmId ?? id;
  const { vm } = await fs().vms.get({ vmId });
  const appDir = config.appDir;
  const script =
    `bash -lc 'cd ${appDir} && ` +
    `git config user.email "preview@freestyle.local" && ` +
    `git config user.name "Freestyle Preview" && ` +
    `git checkout -B ${shq(opts.branch)} && ` +
    `git add -A && ` +
    `(git commit -m ${shq(opts.message)} || echo nothing-to-commit) && ` +
    `git push -u origin ${shq(opts.branch)} --force'`;
  const out = await execChecked(vm as unknown as VmHandle, script, 5 * 60_000, "commit-push");
  return { pushed: true, branch: opts.branch, log: out.slice(-2000) };
}

/** Tear down a preview VM. */
export async function teardownPreview(id: string): Promise<void> {
  const status = boots.get(id);
  const vmId = status?.vmId ?? id;
  boots.delete(id);
  await fs().vms.delete({ vmId });
}
