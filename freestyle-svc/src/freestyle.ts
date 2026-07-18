/**
 * Freestyle preview (atlas #259) — a persistent VM whose domain serves the live app.
 *
 * Written against the CURRENT `freestyle` SDK (the old `freestyle-sandboxes` / `requestDevServer`
 * is deprecated). The model:
 *   1. `vms.create({ persistence: "persistent" })` → a warm VM + its `domains[]`.
 *   2. `domains.mappings.create({ domain, vmId, vmPort })` → route the domain to the app's port.
 *   3. In-VM boot (`vm.exec` + `vm.fs`): clone the repo, inject env (Neon `DATABASE_URL`), install,
 *      and start the dev server bound to 0.0.0.0:<port>, DETACHED so it survives exec returning.
 *
 * The domain + mapping are available in seconds, so `createPreview` returns the preview URL
 * immediately and runs the (minutes-long) clone/install/dev-server boot in the BACKGROUND, tracking
 * progress in an in-memory map that `getStatus` reports. The frontend already polls + has a Refresh
 * button, so the iframe picks the app up once it's live.
 *
 * ⚠️ LIVE-ITERATION POINTS (verify against real Freestyle on first deploy): (a) dev-server detach
 * reliability, (b) host binding to 0.0.0.0, (c) the domain→port mapping actually serving :<port>.
 */
import { Freestyle } from "freestyle";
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

/** Shell single-quote escape (values originate in our own system, but quote defensively). */
function shq(s: string): string {
  return `'${String(s).replace(/'/g, `'\\''`)}'`;
}

/** Embed a token into an https git URL for private clone/push (x-access-token scheme). */
function authedUrl(url: string, token?: string): string {
  if (!token) return url;
  try {
    const u = new URL(url);
    if (u.protocol === "https:") {
      u.username = "x-access-token";
      u.password = token;
      return u.toString();
    }
  } catch {
    /* not a URL we can rewrite — use as-is */
  }
  return url;
}

export interface CreatePreviewInput {
  repoUrl?: string;
  gitToken?: string; // optional token to clone/push a private repo
  env?: Record<string, string>; // injected as .env / .env.local (e.g. Neon DATABASE_URL)
  brief?: string;
  runId?: string;
  name?: string;
  installCommand?: string;
  startCommand?: string;
  devPort?: number;
}

export interface PreviewResult {
  vmId: string;
  previewUrl: string;
  domains: string[];
}

type BootState = "booting" | "ready" | "failed";
interface BootStatus {
  vmId: string;
  state: BootState;
  devPort: number;
  log: string;
  error?: string;
}
// In-memory boot tracking. Ephemeral (lost on restart) — the VM is persistent, so a lost boot can
// be re-driven by re-launching; acceptable for a preview. Keyed by vmId.
const boots = new Map<string, BootStatus>();

/** A Vm handle is untyped here to avoid coupling to the SDK's internal Vm class shape. */
type VmHandle = {
  exec(o: { command: string; timeoutMs?: number }): Promise<{
    stdout?: string | null;
    stderr?: string | null;
    statusCode?: number | null;
  }>;
  fs: { writeTextFile(path: string, content: string): Promise<void> };
};

/** exec that throws on non-zero exit (for steps that MUST succeed: clone, install). */
async function execChecked(vm: VmHandle, command: string, timeoutMs: number, label: string): Promise<string> {
  const res = await vm.exec({ command, timeoutMs });
  const code = res.statusCode ?? 0;
  const out = `${res.stdout ?? ""}${res.stderr ?? ""}`;
  if (code !== 0) {
    throw new Error(`step "${label}" failed [exit ${code}]: ${out.slice(-800)}`);
  }
  return out;
}

/** Clone → inject env → install → start dev server (detached). Runs in the background. */
async function bootApp(vm: VmHandle, vmId: string, input: CreatePreviewInput, devPort: number): Promise<void> {
  const status = boots.get(vmId)!;
  const append = (line: string) => {
    status.log = `${status.log}${status.log ? "\n" : ""}${line}`.slice(-8000);
  };
  const appDir = config.appDir;
  const install = input.installCommand || config.installCommand;
  const start = input.startCommand || config.startCommand;

  // 1. Clone the repo (shallow) or make an empty app dir.
  if (input.repoUrl) {
    const clone = authedUrl(input.repoUrl, input.gitToken);
    append(`clone ${input.repoUrl} → ${appDir}`);
    await execChecked(vm, `rm -rf ${appDir} && git clone --depth 1 ${shq(clone)} ${appDir}`, 5 * 60_000, "clone");
  } else {
    await execChecked(vm, `mkdir -p ${appDir}`, 30_000, "mkdir");
  }

  // 2. Inject env → .env + .env.local (Next.js reads .env.local; most tools read .env).
  const env = input.env || {};
  const keys = Object.keys(env);
  if (keys.length) {
    const dotenv = keys.map((k) => `${k}=${env[k]}`).join("\n") + "\n";
    await vm.fs.writeTextFile(`${appDir}/.env`, dotenv);
    await vm.fs.writeTextFile(`${appDir}/.env.local`, dotenv);
    append(`injected env: ${keys.join(", ")}`);
  }

  // 3. Install dependencies (can take minutes).
  append(`install: ${install}`);
  await execChecked(vm, `cd ${appDir} && ${install}`, 15 * 60_000, "install");

  // 4. Start the dev server DETACHED (survives exec returning) bound to 0.0.0.0:<port> so the VM's
  //    domain mapping can reach it. HOST/HOSTNAME/PORT cover most dev servers; the dev script must
  //    bind to 0.0.0.0 (Next `next dev` does; Vite needs `--host`).
  const startScript =
    `cd ${appDir} && ` +
    `HOST=0.0.0.0 HOSTNAME=0.0.0.0 PORT=${devPort} BROWSER=none CI=1 ` +
    `setsid nohup ${start} > /tmp/devserver.log 2>&1 < /dev/null &`;
  await vm.exec({ command: startScript, timeoutMs: 30_000 });
  append(`dev server launched: ${start} on 0.0.0.0:${devPort}`);

  // 5. Wait (best-effort) for it to answer, so status flips to "ready".
  const ready = await waitForReady(vm, devPort, 20);
  status.state = ready ? "ready" : "booting";
  append(ready ? "dev server is answering" : "dev server not answering yet (still booting)");
}

/** Poll the dev server inside the VM until it answers (or attempts run out). */
async function waitForReady(vm: VmHandle, devPort: number, attempts: number): Promise<boolean> {
  for (let i = 0; i < attempts; i++) {
    try {
      const res = await vm.exec({
        command: `curl -s -o /dev/null -w '%{http_code}' http://localhost:${devPort}/ || true`,
        timeoutMs: 10_000,
      });
      const code = `${res.stdout ?? ""}`.trim();
      if (code && code !== "000") return true;
    } catch {
      /* transient — keep polling */
    }
    await sleep(3000);
  }
  return false;
}

/**
 * Provision a preview VM, map its domain to the dev port, and kick off the in-VM boot in the
 * background. Returns the preview URL immediately (the domain exists before the app is built).
 */
export async function createPreview(input: CreatePreviewInput): Promise<PreviewResult> {
  const devPort = input.devPort || config.defaultDevPort;

  const { vm, vmId, domains } = await fs().vms.create({
    persistence: { type: "persistent" }, // keep it warm for interactive iteration
    idleTimeoutSeconds: config.idleTimeoutSeconds,
    name: input.name ?? null,
  });

  const domain = domains && domains.length > 0 ? domains[0] : "";
  if (domain) {
    // Route the domain to the app's dev-server port so it serves the running app.
    await fs().domains.mappings.create({ domain, vmId, vmPort: devPort });
  }

  boots.set(vmId, { vmId, state: "booting", devPort, log: "" });
  // Fire-and-forget: the domain/URL is ready now; the clone/install/dev boot takes minutes.
  bootApp(vm as unknown as VmHandle, vmId, input, devPort).catch((err) => {
    const s = boots.get(vmId);
    if (s) {
      s.state = "failed";
      s.error = (err as Error).message;
      s.log = `${s.log}\nBOOT FAILED: ${(err as Error).message}`.slice(-8000);
    }
  });

  return { vmId, previewUrl: domain ? `https://${domain}` : "", domains: domains ?? [] };
}

/** Report boot progress for a preview VM. */
export function getStatus(vmId: string): BootStatus | null {
  return boots.get(vmId) ?? null;
}

/**
 * Commit + push the working tree from a preview VM to a branch (the promote-to-PR gate). The PR
 * itself is opened by the API (which holds the GitHub credentials); this just pushes the branch.
 */
export async function commitPush(
  vmId: string,
  opts: { branch: string; message: string; gitToken?: string },
): Promise<{ pushed: boolean; branch: string; log: string }> {
  const { vm } = await fs().vms.get({ vmId });
  const handle = vm as unknown as VmHandle;
  const appDir = config.appDir;

  // If a token is provided, point origin at the authenticated URL so `git push` can write. Read
  // the current origin, rewrite it in JS (robust — no fragile in-shell sed), then set it back.
  // (When the preview was cloned with a token, origin already carries it and this is a no-op.)
  if (opts.gitToken) {
    const cur = await handle.exec({ command: `git -C ${appDir} remote get-url origin`, timeoutMs: 15_000 });
    const originUrl = `${cur.stdout ?? ""}`.trim();
    if (originUrl) {
      const authed = authedUrl(originUrl.replace(/x-access-token:[^@]*@/, ""), opts.gitToken);
      await execChecked(handle, `git -C ${appDir} remote set-url origin ${shq(authed)}`, 15_000, "set-remote");
    }
  }

  const script =
    `cd ${appDir} && ` +
    `git config user.email 'preview@freestyle.local' && ` +
    `git config user.name 'Freestyle Preview' && ` +
    `git checkout -B ${shq(opts.branch)} && ` +
    `git add -A && ` +
    `(git commit -m ${shq(opts.message)} || echo 'nothing to commit') && ` +
    `git push -u origin ${shq(opts.branch)} --force`;

  const out = await execChecked(handle, script, 5 * 60_000, "commit-push");
  return { pushed: true, branch: opts.branch, log: out.slice(-2000) };
}

/** Tear down a preview VM (on spec done / cleanup). */
export async function teardownPreview(vmId: string): Promise<void> {
  boots.delete(vmId);
  await fs().vms.delete({ vmId });
}
