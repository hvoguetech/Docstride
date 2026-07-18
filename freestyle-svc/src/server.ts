/**
 * freestyle-svc HTTP API (atlas #259) — the standalone Freestyle preview service.
 *
 * Endpoints (all but /healthz require `Authorization: Bearer <FREESTYLE_SERVICE_SECRET>`):
 *   GET    /healthz                     → liveness
 *   POST   /preview                     → provision a preview VM, return { previewUrl, vmId, domains }
 *   GET    /preview/:vmId/status        → in-VM boot progress { state, log, ready }
 *   POST   /preview/:vmId/commit-push   → commit + push a branch from the VM (promote gate)
 *   DELETE /preview/:vmId               → tear down the VM
 */
import { timingSafeEqual } from "node:crypto";
import Fastify from "fastify";
import { config } from "./config.js";
import { createPreview, getStatus, commitPush, teardownPreview, freestyleEnabled } from "./freestyle.js";

const app = Fastify({ logger: true, bodyLimit: 4 * 1024 * 1024 });

function secretMatches(token: string): boolean {
  const a = Buffer.from(token);
  const b = Buffer.from(config.serviceSecret);
  return a.length === b.length && timingSafeEqual(a, b);
}

// Shared-secret gate on everything except the health check. The service runs private (no public
// domain); this defends against anything reaching it on the private network without the secret.
app.addHook("onRequest", async (req, reply) => {
  if (req.raw.url === "/healthz") return;
  const header = req.headers["authorization"];
  const token = typeof header === "string" && header.startsWith("Bearer ") ? header.slice(7) : "";
  if (!token || !secretMatches(token)) {
    return reply.code(401).send({ error: "unauthorized" });
  }
});

app.get("/healthz", async () => ({ ok: true, freestyle: freestyleEnabled() }));

interface CreateBody {
  repoUrl?: string;
  gitToken?: string;
  env?: Record<string, string>;
  brief?: string;
  runId?: string;
  name?: string;
  installCommand?: string;
  startCommand?: string;
  devPort?: number;
}

app.post<{ Body: CreateBody }>("/preview", async (req, reply) => {
  if (!freestyleEnabled()) {
    return reply.code(503).send({ error: "FREESTYLE_API_KEY unset — preview disabled" });
  }
  try {
    const result = await createPreview(req.body ?? {});
    return { previewUrl: result.previewUrl, vmId: result.vmId, domains: result.domains };
  } catch (err) {
    req.log.error(err, "createPreview failed");
    return reply.code(502).send({ error: (err as Error).message });
  }
});

app.get<{ Params: { vmId: string } }>("/preview/:vmId/status", async (req, reply) => {
  const status = getStatus(req.params.vmId);
  if (!status) return reply.code(404).send({ error: "unknown vmId (no boot tracked)" });
  return { vmId: status.vmId, state: status.state, ready: status.state === "ready", log: status.log, error: status.error };
});

app.post<{ Params: { vmId: string }; Body: { branch?: string; message?: string; gitToken?: string } }>(
  "/preview/:vmId/commit-push",
  async (req, reply) => {
    if (!freestyleEnabled()) return reply.code(503).send({ error: "preview disabled" });
    const branch = req.body?.branch || "preview";
    const message = req.body?.message || "Preview changes";
    try {
      const result = await commitPush(req.params.vmId, { branch, message, gitToken: req.body?.gitToken });
      return result;
    } catch (err) {
      req.log.error(err, "commitPush failed");
      return reply.code(502).send({ error: (err as Error).message });
    }
  },
);

app.delete<{ Params: { vmId: string } }>("/preview/:vmId", async (req, reply) => {
  if (!freestyleEnabled()) return reply.code(503).send({ error: "preview disabled" });
  try {
    await teardownPreview(req.params.vmId);
    return { deleted: true, vmId: req.params.vmId };
  } catch (err) {
    req.log.error(err, "teardownPreview failed");
    return reply.code(502).send({ error: (err as Error).message });
  }
});

app
  .listen({ host: "0.0.0.0", port: config.port })
  .then((addr) => app.log.info(`freestyle-svc listening on ${addr}`))
  .catch((err) => {
    app.log.error(err, "failed to start");
    process.exit(1);
  });
