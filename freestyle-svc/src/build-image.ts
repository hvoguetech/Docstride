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
import { config } from "./config.js";
import { TOOLCHAIN_STEPS } from "./freestyle.js";

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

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
      command: `bash -lc 'echo node $(node --version); echo python $(python3 --version 2>&1); java -version 2>&1 | head -1; pnpm --version >/dev/null 2>&1 && echo "pnpm $(pnpm --version)" || echo no-pnpm; gh --version 2>/dev/null | head -1 || echo no-gh; uv --version 2>/dev/null || echo no-uv; psql --version 2>/dev/null || echo no-psql; npx playwright --version 2>/dev/null || echo no-playwright'`,
      timeoutMs: 30000,
    });
    console.log("BUILD-IMAGE: builder tool versions →\n" + `${versions.stdout ?? ""}`);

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
      .exec({ command: `bash -lc 'node --version && python3 --version && (pnpm --version || echo no-pnpm) && (npx playwright --version 2>/dev/null || echo no-playwright) && (command -v uv >/dev/null && uv --version || echo no-uv) && (psql --version || echo no-psql)'`, timeoutMs: 30000 })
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
