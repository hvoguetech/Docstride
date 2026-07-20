/** One-off: boot a VM from the current snapshot and dump the LOGIN-shell PATH + where node lives,
 *  so we place pnpm where previews will actually find it. Run:
 *    npm run build && railway run --service freestyle-svc --environment production -- node dist/diag.js
 */
import { Freestyle } from "freestyle";
import { config } from "./config.js";

async function main() {
  const fs = new Freestyle({ apiKey: config.freestyleApiKey });
  if (!config.snapshotId) throw new Error("FREESTYLE_SNAPSHOT_ID not set");
  const boot: any = await fs.vms.create({ snapshotId: config.snapshotId, persistence: { type: "sticky", priority: 1 } } as any);
  try {
    const cmd =
      `bash -lc '` +
      `echo "PATH=$PATH"; ` +
      `echo "node=$(command -v node)"; ` +
      `echo "nodedir=$(dirname "$(command -v node)" 2>/dev/null)"; ` +
      `echo "npm_prefix=$(npm prefix -g 2>/dev/null)"; ` +
      `echo "--- pnpm anywhere ---"; find / -name pnpm -type f 2>/dev/null | head; ` +
      `echo "--- profile.d ---"; ls -la /etc/profile.d 2>/dev/null; ` +
      `echo "--- .bashrc tail ---"; tail -20 ~/.bashrc 2>/dev/null` +
      `'`;
    const r: any = await boot.vm.exec({ command: cmd, timeoutMs: 45000 });
    console.log(`${r.stdout ?? ""}${r.stderr ?? ""}`);
  } finally {
    await boot.vm.delete().catch(() => {});
  }
}
main().catch((e) => { console.error("DIAG ERROR", e); process.exit(1); });
