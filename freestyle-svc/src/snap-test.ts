/**
 * Snapshot capability probe (atlas #310 follow-up) — checks whether the (upgraded) Freestyle plan
 * now supports the snapshot / custom-image path that previously returned INTERNAL_ERROR.
 *
 * Run with the service env injected locally:
 *   npm run build && railway run --service freestyle-svc --environment production -- node dist/snap-test.js
 *
 * It: creates a node VM → writes a marker + a tiny "baked tool" → snapshots it → polls to ready →
 * boots a NEW VM from the snapshot → verifies the marker survived → tears everything down.
 * Prints RESULT=PASS if snapshots work end-to-end.
 */
import { Freestyle } from "freestyle";
import { VmNodeJs } from "@freestyle-sh/with-nodejs";
import { config } from "./config.js";

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

async function main() {
  const fs = new Freestyle({ apiKey: config.freestyleApiKey });

  console.log("SNAP-TEST: creating a node VM…");
  const created: any = await fs.vms.create({
    with: { node: new VmNodeJs() },
    persistence: { type: "sticky", priority: 1 },
  } as any);
  const vm: any = created.vm;
  const vmId: string = created.vmId;
  console.log("SNAP-TEST: vm created", vmId);

  let snapshotId = "";
  let snapState = "";
  let markerFromSnapshot = "";
  try {
    // Bake a marker so we can prove the snapshot captured our filesystem changes.
    await vm.exec({ command: `bash -lc 'echo atlas-image-ok > /root/.atlas-image && node --version'`, timeoutMs: 30000 });

    console.log("SNAP-TEST: creating snapshot (previously INTERNAL_ERROR on the old plan)…");
    const snap: any = await vm.snapshot({ name: "atlas-agent-image-probe" });
    snapshotId = snap.snapshotId;
    console.log("SNAP-TEST: snapshot created →", snapshotId);

    // Poll to ready (snapshot builds are async).
    let st: any = await fs.vms.snapshots.get({ snapshotId });
    for (let i = 0; i < 90 && st.state === "building"; i++) {
      await sleep(5000);
      st = await fs.vms.snapshots.get({ snapshotId });
      console.log(`  [${(i + 1) * 5}s] snapshot state=${st.state}`);
    }
    snapState = st.state ?? "unknown";
    console.log("SNAP-TEST: snapshot final state →", snapState);

    if (snapState === "ready") {
      console.log("SNAP-TEST: booting a NEW VM from the snapshot…");
      const boot: any = await fs.vms.create({
        snapshotId,
        persistence: { type: "sticky", priority: 1 },
      } as any);
      const check: any = await boot.vm.exec({ command: `bash -lc 'cat /root/.atlas-image 2>/dev/null'`, timeoutMs: 30000 });
      markerFromSnapshot = `${check.stdout ?? ""}`.trim();
      console.log("SNAP-TEST: marker read from snapshot-booted VM →", JSON.stringify(markerFromSnapshot));
      await boot.vm.delete().catch(() => {});
    }
  } catch (e) {
    console.error("SNAP-TEST: snapshot path FAILED →", (e as Error).message);
  } finally {
    await vm.delete().catch(() => {});
  }

  const pass = snapState === "ready" && markerFromSnapshot === "atlas-image-ok";
  console.log(`\nSNAP-TEST: RESULT=${pass ? "PASS — snapshots work; we can bake a Freestyle image" : "FAIL/PARTIAL — snapshotId=" + (snapshotId || "(none)") + " state=" + (snapState || "(error)")}`);
  process.exit(pass ? 0 : 1);
}

main().catch((e) => { console.error("SNAP-TEST: ERROR →", e); process.exit(2); });
