/**
 * Core-loop validation spike (atlas #315) — can Claude Code autonomously BUILD in a Freestyle VM
 * booted from our agent image? Boots a VM from the snapshot, runs `claude -p` headless on a tiny
 * self-contained task (write a server.js + package.json), and checks the files were produced.
 * No LangGraph, no ros skills — just the raw build capability.
 *
 * Run (needs both keys):
 *   npm run build && ANTHROPIC_API_KEY=<key> railway run --service freestyle-svc --environment production -- node dist/agent-build-test.js
 */
import { Freestyle } from "freestyle";
import { config } from "./config.js";

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

async function main() {
  const key = process.env.ANTHROPIC_API_KEY;
  if (!key) throw new Error("ANTHROPIC_API_KEY required (pass it into railway run)");
  if (!config.snapshotId) throw new Error("FREESTYLE_SNAPSHOT_ID not set");

  const fs = new Freestyle({ apiKey: config.freestyleApiKey });
  console.log("AGENT-BUILD-TEST: booting VM from the agent snapshot…");
  const boot: any = await fs.vms.create({ snapshotId: config.snapshotId, persistence: { type: "sticky", priority: 1 } } as any);
  const vm: any = boot.vm;

  const dir = "/root/agent-build";
  const task =
    "Create a minimal Node HTTP server in server.js that responds with the text " +
    "'hello from the agent' to GET / and listens on process.env.PORT || 3000, plus a package.json " +
    "whose start script runs it. Keep it to exactly those two files. Do not run or install anything.";
  try {
    // Run Claude Code headless + autonomous, DETACHED (a multi-minute blocking exec drops the
    // Freestyle exec connection). Key lives in the uploaded script, not a logged command line.
    const script =
      `#!/usr/bin/env bash\n` +
      `export ANTHROPIC_API_KEY=${JSON.stringify(key)}\n` +
      `export DISABLE_AUTOUPDATER=1\n` +
      `mkdir -p ${dir} && cd ${dir} && git init -q\n` +
      `echo running > /tmp/agent.state\n` +
      // --dangerously-skip-permissions is refused as root; acceptEdits auto-approves file edits
      // (our task is file-only). --bare = no hooks/skills/auto-memory for a clean headless run.
      `timeout 600 claude -p ${JSON.stringify(task)} --permission-mode acceptEdits --bare --max-turns 30 > /tmp/agent.log 2>&1\n` +
      `echo "exit=$?" > /tmp/agent.state\n` +
      `touch /tmp/agent.done\n`;
    await vm.fs.writeTextFile("/tmp/agent-build.sh", script);
    await vm.exec({ command: `bash -lc 'setsid nohup bash /tmp/agent-build.sh >/tmp/agent.out 2>&1 </dev/null & echo launched'`, timeoutMs: 20000 });
    console.log("AGENT-BUILD-TEST: claude launched; polling (up to ~12m)…");

    let done = false;
    for (let i = 0; i < 150; i++) { // 150 × 5s
      await sleep(5000);
      const r: any = await vm
        .exec({ command: `bash -lc 'test -f /tmp/agent.done && echo DONE || tail -1 /tmp/agent.log 2>/dev/null'`, timeoutMs: 15000 })
        .catch(() => ({ stdout: "" }));
      const o = `${r.stdout ?? ""}`.trim();
      if (o.includes("DONE")) { done = true; break; }
      if (i % 3 === 0) console.log(`  [${i * 5}s] ${o.slice(-140)}`);
    }
    if (!done) console.log("AGENT-BUILD-TEST: timed out waiting for the agent");

    const res: any = await vm.exec({
      command: `bash -lc 'echo "state=$(cat /tmp/agent.state 2>/dev/null)"; echo "--- files ---"; ls -la ${dir}; echo "--- server.js ---"; cat ${dir}/server.js 2>/dev/null | head -40; echo "--- claude log tail ---"; tail -25 /tmp/agent.log 2>/dev/null'`,
      timeoutMs: 30000,
    });
    const out = `${res.stdout ?? ""}${res.stderr ?? ""}`;
    console.log(out);
    const pass = /server\.js/.test(out) && /hello from the agent/i.test(out);
    console.log(`\nAGENT-BUILD-TEST: RESULT=${pass ? "PASS — Claude Code built code in the Freestyle VM" : "REVIEW (see log above)"}`);
    process.exit(pass ? 0 : 1);
  } finally {
    await vm.delete().catch(() => {});
  }
}
main().catch((e) => { console.error("AGENT-BUILD-TEST: ERROR →", e); process.exit(2); });
