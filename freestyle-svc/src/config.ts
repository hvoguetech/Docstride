/**
 * freestyle-svc config (atlas #259).
 *
 * A MINIMAL, standalone Freestyle preview service — decoupled from the E2B orchestrator. It does
 * one thing: provision a Freestyle VM that clones a repo, runs its dev server, and serves it on a
 * preview domain. It needs only the Freestyle API key + a shared secret (so the API can authenticate
 * over the private network). No E2B, no Redis, no state store.
 */
function req(name: string): string {
  const v = process.env[name];
  if (!v) throw new Error(`Missing required env var: ${name}`);
  return v;
}
function opt(name: string, fallback = ""): string {
  return process.env[name] ?? fallback;
}

export const config = {
  // The Freestyle API key lives ONLY here (control plane) — never injected into a VM.
  freestyleApiKey: req("FREESTYLE_API_KEY"),
  // Shared secret the API presents as `Authorization: Bearer <secret>`. Required: the service runs
  // private (no public domain) but this defends against anything reaching it without the secret.
  serviceSecret: req("FREESTYLE_SERVICE_SECRET"),
  port: Number(opt("PORT", "3000")),

  // In-VM boot defaults — overridable per /preview request.
  defaultDevPort: Number(opt("PREVIEW_DEV_PORT", "3000")),
  installCommand: opt("PREVIEW_INSTALL_COMMAND", "npm install"),
  startCommand: opt("PREVIEW_START_COMMAND", "npm run dev"),
  appDir: opt("PREVIEW_APP_DIR", "/root/app"),
  idleTimeoutSeconds: Number(opt("PREVIEW_IDLE_TIMEOUT_SECONDS", String(30 * 60))),
  // VM persistence: "persistent" needs a paid plan; "sticky" (priority-evicted) keeps it warm for
  // interactive iteration on any plan; "ephemeral" dies on idle. Default sticky.
  persistence: opt("PREVIEW_PERSISTENCE", "sticky") as "persistent" | "sticky" | "ephemeral",
  stickyPriority: Number(opt("PREVIEW_STICKY_PRIORITY", "1")),
  // Prebaked Freestyle snapshot image (built by build-image.ts) with the full toolchain baked in.
  // When set, preview VMs boot from it (fast, no boot-time toolchain install). Empty → boot the
  // declared runtimes + install the toolchain at boot.
  snapshotId: opt("FREESTYLE_SNAPSHOT_ID", ""),
};
