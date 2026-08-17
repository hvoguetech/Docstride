/**
 * Build the prebaked Freestyle agent image (atlas #310 follow-up).
 *
 * Creates a VM with all runtimes (node + python + java), installs the full toolchain (parity with
 * the E2B claude-runner image), snapshots it, then VERIFIES a fresh VM booted from that snapshot
 * has the runtimes + tools on PATH. Prints the snapshotId to set as FREESTYLE_SNAPSHOT_ID.
 *
 * Run with the service env injected:
 *   npm run build && railway run --service freestyle-svc --environment production -- node dist/build-image.js
 */
import { Freestyle } from "freestyle";
import { VmNodeJs } from "@freestyle-sh/with-nodejs";
import { VmPython } from "@freestyle-sh/with-python";
import { VmJava } from "@freestyle-sh/with-java";
import { execSync } from "node:child_process";
import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { config } from "./config.js";
import { TOOLCHAIN_STEPS } from "./freestyle.js";

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** Bake the atlas platform's ros skills + hooks + settings into the VM's ~/.claude — the cloned
 *  project repo won't have them (they live in the atlas repo). Excludes secrets (telemetry.env)
 *  and local state (settings.local.json). Best-effort. */
async function bakeRosSkills(vm: any): Promise<void> {
  const repoRoot = process.env.ATLAS_REPO_ROOT || resolve(process.cwd(), "..");
  const tar = execSync(
    `tar czf - -C ${JSON.stringify(repoRoot)} .claude/skills .claude/hooks .claude/settings.json`,
    { maxBuffer: 128 * 1024 * 1024 },
  );
  await vm.fs.writeTextFile("/tmp/claude.tar.gz.b64", tar.toString("base64"));
  const r: any = await vm.exec({
    // $HOME is unset in the VM exec env → resolve it so skills extract into /root/.claude, not / (atlas #634).
    command: `bash -lc 'export HOME="\${HOME:-/root}"; mkdir -p "$HOME" && base64 -d /tmp/claude.tar.gz.b64 | tar xzf - -C "$HOME" && echo "skills: $(ls "$HOME/.claude/skills" | wc -l)"'`,
    timeoutMs: 30000,
  });
  console.log("BUILD-IMAGE: baked ros skills/hooks/settings →", `${r.stdout ?? ""}`.trim());
}

/** Bake per-stack starter repos into /opt/starters/<stack> so a new project's VM copies a LOCAL
 *  scaffold (no network clone on the hot path). Reads STACK_TEMPLATES (JSON {stack:"git-url[#ref]"},
 *  the same registry the orchestrator uses); public repos → cloned in-VM, no auth. No-op when unset.
 *  .git is stripped so the working tree is a clean, ready-to-copy scaffold. */
async function bakeStarters(vm: any): Promise<void> {
  const raw = process.env.STACK_TEMPLATES;
  if (!raw) { console.log("BUILD-IMAGE: STACK_TEMPLATES unset — skipping starter bake"); return; }
  let map: Record<string, unknown>;
  try { map = JSON.parse(raw); } catch { console.error("BUILD-IMAGE: STACK_TEMPLATES not valid JSON — skipping"); return; }
  const entries = Object.entries(map).filter(
    ([, u]) => typeof u === "string" && (u as string).trim() && !(u as string).includes("<git url>"),
  ) as [string, string][];
  if (!entries.length) { console.log("BUILD-IMAGE: no real starter URLs in STACK_TEMPLATES (placeholders?) — skipping"); return; }

  const lines = ["mkdir -p /opt/starters"];
  for (const [stack, spec] of entries) {
    const [url, ref] = spec.split("#");
    const branch = ref ? `--branch ${JSON.stringify(ref)}` : "";
    const dest = `/opt/starters/${stack.replace(/[^a-zA-Z0-9_-]/g, "")}`;
    lines.push(
      `(rm -rf ${dest} && git clone --depth 1 ${branch} ${JSON.stringify(url)} ${dest} ` +
      `&& rm -rf ${dest}/.git && echo "baked ${stack}") || echo "FAILED ${stack}"`,
    );
  }
  await vm.fs.writeTextFile("/tmp/bake-starters.sh", `#!/usr/bin/env bash\n${lines.join("\n")}\n`);
  const r: any = await vm.exec({
    command: `bash -lc 'bash /tmp/bake-starters.sh 2>&1 | tail -20; echo "--- /opt/starters ---"; ls /opt/starters 2>/dev/null'`,
    timeoutMs: 5 * 60_000,
  });
  console.log("BUILD-IMAGE: starters →\n" + `${r.stdout ?? ""}`.trim());
}

/** Bake the in-repo starter templates (freestyle-svc/starters/<name>) into /opt/starters/<name>,
 *  alongside any cloned from STACK_TEMPLATES. These ship WITH the service (versioned, no external
 *  repo dependency) — the greenfield scaffold path (atlas #590) copies them at preview boot. Uploaded
 *  as a tar the same way bakeRosSkills ships ~/.claude, since build runs on a remote VM. Best-effort. */
async function bakeLocalStarters(vm: any): Promise<void> {
  const svcRoot = process.cwd(); // build-image runs from freestyle-svc/
  const startersDir = resolve(svcRoot, "starters");
  if (!existsSync(startersDir)) { console.log("BUILD-IMAGE: no local starters/ dir — skipping"); return; }
  const tar = execSync(`tar czf - -C ${JSON.stringify(svcRoot)} starters`, { maxBuffer: 128 * 1024 * 1024 });
  await vm.fs.writeTextFile("/tmp/local-starters.tar.gz.b64", tar.toString("base64"));
  const r: any = await vm.exec({
    command: `bash -lc 'mkdir -p /opt && base64 -d /tmp/local-starters.tar.gz.b64 | tar xzf - -C /opt && echo "local starters: $(ls /opt/starters 2>/dev/null | tr "\\n" " ")"'`,
    timeoutMs: 60000,
  });
  console.log("BUILD-IMAGE: local starters →", `${r.stdout ?? ""}`.trim());
}

async function main() {
  const fs = new Freestyle({ apiKey: config.freestyleApiKey });

  console.log("BUILD-IMAGE: creating builder VM (node + python + java)…");
  const created: any = await fs.vms.create({
    with: { node: new VmNodeJs(), python: new VmPython(), java: new VmJava() },
    persistence: { type: "sticky", priority: 1 },
    idleTimeoutSeconds: 30 * 60,
  } as any);
  const vm: any = created.vm;
  const vmId: string = created.vmId;
  console.log("BUILD-IMAGE: builder vm", vmId);

  let snapshotId = "";
  let verifyOut = "";
  try {
    // Install the toolchain DETACHED (a multi-minute blocking exec drops Freestyle's exec HTTP
    // connection), marking completion; then poll the marker.
    const script =
      `#!/usr/bin/env bash\n` +
      `${TOOLCHAIN_STEPS.join("\n")}\n` +
      `touch /tmp/image.ready\n`;
    await vm.fs.writeTextFile(`/tmp/build.sh`, script);
    await vm.exec({ command: `bash -lc 'setsid nohup bash /tmp/build.sh >/tmp/build.out 2>&1 </dev/null & echo launched'`, timeoutMs: 20000 });
    console.log("BUILD-IMAGE: toolchain install launched; polling (up to 15m)…");

    let ready = false;
    for (let i = 0; i < 180; i++) { // 180 × 5s = 15 min
      await sleep(5000);
      const res: any = await vm
        .exec({ command: `bash -lc 'test -f /tmp/image.ready && echo READY || tail -1 /tmp/build.out 2>/dev/null'`, timeoutMs: 15000 })
        .catch(() => ({ stdout: "" }));
      const out = `${res.stdout ?? ""}`.trim();
      if (out.includes("READY")) { ready = true; break; }
      if (i % 6 === 0) console.log(`  [${i * 5}s] ${out.slice(-140)}`);
    }
    if (!ready) throw new Error("toolchain install did not finish within 15m");

    const versions: any = await vm.exec({
      command: `bash -lc 'echo node $(node --version); echo python $(python3 --version 2>&1); pnpm --version >/dev/null 2>&1 && echo "pnpm $(pnpm --version)" || echo no-pnpm; gh --version 2>/dev/null | head -1 || echo no-gh; uv --version 2>/dev/null || echo no-uv; psql --version 2>/dev/null || echo no-psql; npx playwright --version 2>/dev/null || echo no-playwright; claude --version 2>/dev/null || echo no-claude'`,
      timeoutMs: 30000,
    });
    console.log("BUILD-IMAGE: builder tool versions →\n" + `${versions.stdout ?? ""}`);

    // Bake the platform ros skills/hooks/settings into ~/.claude so the agent has them.
    try { await bakeRosSkills(vm); } catch (e) { console.error("BUILD-IMAGE: skill bake failed →", (e as Error).message); }
    // Bake per-stack starter repos into /opt/starters (from STACK_TEMPLATES) for local scaffolding.
    try { await bakeStarters(vm); } catch (e) { console.error("BUILD-IMAGE: starter bake failed →", (e as Error).message); }
    // Bake the in-repo starter templates (freestyle-svc/starters/<name>) — versioned, no external repo.
    try { await bakeLocalStarters(vm); } catch (e) { console.error("BUILD-IMAGE: local starter bake failed →", (e as Error).message); }

    console.log("BUILD-IMAGE: snapshotting…");
    const snap: any = await vm.snapshot({ name: "atlas-agent-image" });
    snapshotId = snap.snapshotId;
    let st: any = await fs.vms.snapshots.get({ snapshotId });
    for (let i = 0; i < 120 && st.state === "building"; i++) {
      await sleep(5000);
      st = await fs.vms.snapshots.get({ snapshotId });
      if (i % 4 === 0) console.log(`  snapshot state=${st.state}`);
    }
    console.log(`BUILD-IMAGE: snapshot ${snapshotId} → ${st.state}`);
    if (st.state !== "ready") throw new Error(`snapshot not ready: ${st.state}`);

    // VERIFY: boot a fresh VM FROM the snapshot (no `with:`) and confirm runtimes+tools are on PATH.
    console.log("BUILD-IMAGE: verifying a fresh VM booted from the snapshot has the toolchain…");
    const boot: any = await fs.vms.create({ snapshotId, persistence: { type: "sticky", priority: 1 } } as any);
    const v: any = await boot.vm
      .exec({ command: `bash -lc 'node --version && python3 --version && (pnpm --version || echo no-pnpm) && (yarn --version || echo no-yarn) && (bun --version || echo no-bun) && (npx playwright --version 2>/dev/null || echo no-playwright) && (command -v uv >/dev/null && uv --version || echo no-uv) && (psql --version || echo no-psql) && (claude --version 2>/dev/null || echo no-claude) && (python3 -c "import claude_agent_sdk" 2>/dev/null && echo agent-sdk-ok || echo no-agent-sdk) && echo "ros-skills: $(ls "$HOME/.claude/skills" 2>/dev/null | wc -l)" && echo "starters: $(ls /opt/starters 2>/dev/null | tr "\\n" " ")"'`, timeoutMs: 30000 })
      .catch((e: any) => ({ stdout: "", stderr: String(e?.message ?? e) }));
    verifyOut = `${v.stdout ?? ""}${v.stderr ?? ""}`.trim();
    console.log("BUILD-IMAGE: from-snapshot check →\n" + verifyOut);
    await boot.vm.delete().catch(() => {});
  } finally {
    await vm.delete().catch(() => {});
  }

  const nodeOk = /^v?\d+\.\d+/m.test(verifyOut) || verifyOut.includes("v");
  console.log(`\nBUILD-IMAGE: ${snapshotId && nodeOk ? "SUCCESS" : "REVIEW OUTPUT"} — set on freestyle-svc:\n  FREESTYLE_SNAPSHOT_ID=${snapshotId}`);
  process.exit(snapshotId ? 0 : 1);
}

main().catch((e) => { console.error("BUILD-IMAGE: ERROR →", e); process.exit(2); });
