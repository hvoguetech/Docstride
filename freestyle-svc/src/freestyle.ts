/**
 * Freestyle preview (atlas #259) — a persistent VM whose domain serves the live app, provisioned
 * from a declarative VmSpec.
 *
 * Uses the documented `freestyle` + `@freestyle-sh/with-*` model (NOT a hand-rolled exec boot):
 *   - Declare the language runtime(s) per `projectType` via `with` (VmNodeJs / VmPython / VmJava).
 *     Freestyle installs + caches them — the VM actually HAS node/python/java, unlike a bare VM.
 *   - `VmSpec` clones the repo (`.repo`), runs install + the dev server as self-healing systemd
 *     services, and `.waitFor` gates readiness; `vms.create({ domains })` maps the domain → dev port.
 *   - The preview URL (`<repoId>.style.dev`) is known as soon as the Freestyle git repo is created,
 *     so `createPreview` returns immediately and the (minutes-long, cached-after-first) VM build runs
 *     in the background — tracked in `boots` and reported by `getStatus`.
 *
 * Identifier: we key previews on the Freestyle **repoId** (stable + known upfront) rather than the
 * vmId (only known once the background build resolves).
 *
 * ⚠️ LIVE-ITERATION POINTS (verify against real Freestyle on first run): python/java dev commands
 * are stack-defaulted + overridable (`startCommand`); private-repo clone auth (`gitToken`) and the
 * Freestyle-repo → GitHub PR bridge (githubSync) are follow-ups.
 */
import { Freestyle, VmSpec } from "freestyle";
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

/** Shell single-quote escape. */
function shq(s: string): string {
  return `'${String(s).replace(/'/g, `'\\''`)}'`;
}

export interface CreatePreviewInput {
  repoUrl?: string;
  projectType?: string; // "nextjs" | "node" | "python" | "java-spring-boot"
  env?: Record<string, string>; // injected (e.g. Neon DATABASE_URL)
  brief?: string;
  runId?: string;
  name?: string;
  installCommand?: string;
  startCommand?: string;
  devPort?: number;
  gitToken?: string;
}

export interface PreviewResult {
  id: string; // == repoId (the stable preview handle)
  previewUrl: string;
  repoId: string;
}

type BootState = "provisioning" | "ready" | "failed";
interface BootStatus {
  id: string;
  repoId: string;
  state: BootState;
  vmId?: string;
  domain: string;
  devPort: number;
  log: string;
  error?: string;
}
// In-memory tracking (ephemeral; VM + repo are durable). Keyed by repoId.
const boots = new Map<string, BootStatus>();

/** Per-stack install/dev defaults (overridable per request). */
function stackDefaults(projectType?: string): { install: string; start: string; port: number } {
  switch ((projectType || "nextjs").toLowerCase()) {
    case "python":
      // FastAPI/uvicorn default — override startCommand for Django/Flask/etc.
      return { install: "pip install -r requirements.txt", start: "python -m uvicorn app.main:app --host 0.0.0.0 --port 3000", port: 3000 };
    case "java-spring-boot":
      return { install: "./mvnw -q -DskipTests package", start: "./mvnw spring-boot:run", port: 3000 };
    default: // nextjs / node
      return { install: "npm install", start: "npm run dev", port: 3000 };
  }
}

/** `export K=V; …` prefix for a bash-run systemd service. */
function envExports(env: Record<string, string>): string {
  return Object.entries(env)
    .map(([k, v]) => `export ${k}=${shq(v)}`)
    .join("; ");
}

/** Build the VmSpec for a project type: runtime(s) + clone + install + dev server + readiness. */
function buildSpec(
  input: CreatePreviewInput,
  appDir: string,
  devPort: number,
  install: string,
  start: string,
): VmSpec {
  const pt = (input.projectType || "nextjs").toLowerCase();
  const env: Record<string, string> = { HOST: "0.0.0.0", PORT: String(devPort), ...(input.env || {}) };
  const readyProbe = `curl -sf http://localhost:${devPort}/ >/dev/null 2>&1`;

  if (pt === "python") {
    const python = new VmPython();
    const node = new VmNodeJs(); // many Python apps also build a JS frontend
    return new VmSpec()
      .with("python", python)
      .with("node", node)
      .repo(input.repoUrl!, appDir)
      .workdir(appDir)
      .systemdService({ name: "install", mode: "oneshot", bash: `cd ${appDir} && ${install}` })
      .systemdService({ name: "app", mode: "service", bash: `${envExports(env)}; cd ${appDir} && ${start}` })
      .waitFor(readyProbe)
      .snapshot();
  }

  if (pt === "java-spring-boot") {
    const java = new VmJava();
    return new VmSpec()
      .with("java", java)
      .repo(input.repoUrl!, appDir)
      .workdir(appDir)
      .systemdService({ name: "install", mode: "oneshot", bash: `cd ${appDir} && ${install}` })
      .systemdService({ name: "app", mode: "service", bash: `${envExports(env)}; cd ${appDir} && ${start}` })
      .waitFor(readyProbe)
      .snapshot();
  }

  // Node / Next.js — the documented workspace/task pattern (systemd-managed install + dev).
  const node = new VmNodeJs();
  const workspace = node.workspace({ path: appDir, install: true });
  const appTask = workspace.task("dev", { env });
  return new VmSpec()
    .with("node", node)
    .repo(input.repoUrl!, appDir)
    .with("workspace", workspace)
    .with("app", appTask)
    .waitFor(readyProbe)
    .snapshot();
}

/** Background: build the VM from the spec, bind the repo, map the domain. */
async function provision(id: string, spec: VmSpec, repoId: string, appDir: string, devPort: number): Promise<void> {
  const status = boots.get(id)!;
  // The create({ spec, domains, git }) overload isn't in the package's public types (types gap);
  // the shape is per the with-* README. Loosen the arg; the return type (vmId) is unaffected.
  const createOpts: any = {
    spec,
    domains: [{ domain: status.domain, vmPort: devPort }],
    git: { repos: [{ repo: repoId, path: appDir }] },
    persistence: { type: "persistent" },
    idleTimeoutSeconds: config.idleTimeoutSeconds,
  };
  const { vmId } = await fs().vms.create(createOpts);
  status.vmId = vmId;
  status.state = "ready";
  status.log = `${status.log}\nVM ${vmId} ready — dev server up at https://${status.domain}`.slice(-8000);
}

/**
 * Provision a preview: fork the repo into Freestyle (stable domain + pushable identity), then build
 * the VM from a per-stack spec in the background. Returns the preview URL immediately.
 */
export async function createPreview(input: CreatePreviewInput): Promise<PreviewResult> {
  if (!input.repoUrl) throw new Error("repoUrl is required");
  const d = stackDefaults(input.projectType);
  const devPort = input.devPort || d.port;
  const install = input.installCommand || d.install;
  const start = input.startCommand || d.start;
  const appDir = config.appDir;

  // 1. Fork the user's repo into a Freestyle git repo → stable domain + a git identity to push to.
  const { repoId } = await fs().git.repos.create({ source: { url: input.repoUrl } });
  const domain = `${repoId}.style.dev`;
  const id = repoId;

  boots.set(id, {
    id, repoId, state: "provisioning", domain, devPort,
    log: `provisioning ${(input.projectType || "nextjs")} preview (install: ${install}; start: ${start})`,
  });

  // 2. Build the VM from the spec in the BACKGROUND (first build is slow, then snapshot-cached).
  const spec = buildSpec(input, appDir, devPort, install, start);
  provision(id, spec, repoId, appDir, devPort).catch((err) => {
    const s = boots.get(id);
    if (s) {
      s.state = "failed";
      s.error = (err as Error).message;
      s.log = `${s.log}\nPROVISION FAILED: ${(err as Error).message}`.slice(-8000);
    }
  });

  return { id, previewUrl: `https://${domain}`, repoId };
}

/** Report provisioning progress for a preview. */
export function getStatus(id: string): BootStatus | null {
  return boots.get(id) ?? null;
}

type VmHandle = {
  exec(o: { command: string; timeoutMs?: number }): Promise<{ stdout?: string | null; stderr?: string | null; statusCode?: number | null }>;
};

async function execChecked(vm: VmHandle, command: string, timeoutMs: number, label: string): Promise<string> {
  const res = await vm.exec({ command, timeoutMs });
  const code = res.statusCode ?? 0;
  const out = `${res.stdout ?? ""}${res.stderr ?? ""}`;
  if (code !== 0) throw new Error(`step "${label}" failed [exit ${code}]: ${out.slice(-800)}`);
  return out;
}

/**
 * Commit + push the working tree from a preview VM to a branch (the promote gate). Pushes to the
 * bound Freestyle repo; the API bridges that to a GitHub PR. (GitHub sync is a follow-up.)
 */
export async function commitPush(
  id: string,
  opts: { branch: string; message: string },
): Promise<{ pushed: boolean; branch: string; log: string }> {
  const status = boots.get(id);
  if (!status?.vmId) throw new Error(`preview ${id} has no VM yet (state: ${status?.state ?? "unknown"})`);
  const { vm } = await fs().vms.get({ vmId: status.vmId });
  const appDir = config.appDir;
  const script =
    `cd ${appDir} && ` +
    `git config user.email 'preview@freestyle.local' && ` +
    `git config user.name 'Freestyle Preview' && ` +
    `git checkout -B ${shq(opts.branch)} && ` +
    `git add -A && ` +
    `(git commit -m ${shq(opts.message)} || echo 'nothing to commit') && ` +
    `git push -u origin ${shq(opts.branch)} --force`;
  const out = await execChecked(vm as unknown as VmHandle, script, 5 * 60_000, "commit-push");
  return { pushed: true, branch: opts.branch, log: out.slice(-2000) };
}

/** Tear down a preview VM (on spec done / cleanup). */
export async function teardownPreview(id: string): Promise<void> {
  const status = boots.get(id);
  boots.delete(id);
  if (status?.vmId) await fs().vms.delete({ vmId: status.vmId });
}
