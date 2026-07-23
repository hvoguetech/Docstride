/**
 * Live smoke test (atlas #259) — exercises the REAL createPreview code path against real Freestyle.
 * Run with the service's env injected locally:
 *   railway run --service freestyle-svc --environment production -- node dist/smoke.js
 * Creates a throwaway preview from a public Next.js repo, polls until the dev server answers,
 * does an external fetch of the preview domain, then tears the VM down. Not shipped/committed.
 */
import { createPreview, getStatus, teardownPreview } from "./freestyle.js";

const REPO = process.env.SMOKE_REPO || "https://github.com/freestyle-sh/freestyle-next";
const TIMEOUT_MS = 12 * 60_000;
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

async function main() {
  const recipe = process.env.SMOKE_RECIPE ? JSON.parse(process.env.SMOKE_RECIPE) : undefined;
  console.log(`SMOKE: createPreview repo=${REPO} recipe=${recipe ? JSON.stringify(recipe) : "(none, projectType=nextjs)"}`);
  const res = await createPreview({ repoUrl: REPO, projectType: "nextjs", runRecipe: recipe });
  console.log("SMOKE: created →", JSON.stringify(res));
  const id = res.id;

  const started = Date.now();
  let final = getStatus(id);
  while (Date.now() - started < TIMEOUT_MS) {
    await sleep(10_000);
    const s = getStatus(id);
    console.log(`SMOKE: [${Math.round((Date.now() - started) / 1000)}s] state=${s?.state} vmId=${s?.vmId ?? "-"}`);
    if (s && (s.state === "ready" || s.state === "failed")) { final = s; break; }
  }
  console.log("SMOKE: final status →", JSON.stringify(final));

  if (final?.state === "ready") {
    try {
      const r = await fetch(`https://${final.domain}/`, { method: "GET", redirect: "manual" });
      console.log(`SMOKE: external GET https://${final.domain}/ → HTTP ${r.status}`);
    } catch (e) {
      console.log("SMOKE: external fetch error →", (e as Error).message);
    }
  }

  console.log("SMOKE: tearing down VM…");
  try { await teardownPreview(id); console.log("SMOKE: torn down"); }
  catch (e) { console.log("SMOKE: teardown error →", (e as Error).message); }

  console.log(`SMOKE: RESULT=${final?.state === "ready" ? "PASS" : "FAIL"} (leftover Freestyle repo ${id} — delete manually if desired)`);
  process.exit(final?.state === "ready" ? 0 : 1);
}

main().catch((e) => { console.error("SMOKE: ERROR →", e); process.exit(2); });
