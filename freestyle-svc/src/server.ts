/**
 * freestyle-svc HTTP API (atlas #259) — the standalone Freestyle preview service.
 *
 * Endpoints (all but /healthz require `Authorization: Bearer <FREESTYLE_SERVICE_SECRET>`):
 *   GET    /healthz                  → liveness
 *   POST   /preview                  → provision a preview VM, return { previewUrl, id, repoId }
 *   GET    /preview/:id/status       → provisioning progress { state, ready, log }
 *   POST   /preview/:id/commit-push  → commit + push a branch from the VM (promote gate)
 *   DELETE /preview/:id              → tear down the VM
 *
 * `id` is the Freestyle repoId (the stable preview handle).
 */
import { timingSafeEqual } from "node:crypto";
import Fastify from "fastify";
import { config } from "./config.js";
import { createPreview, getStatus, vmAlive, commitPush, teardownPreview, runCommands, runAgentTurn, freestyleEnabled, type CreatePreviewInput, type RunCommandsInput, type AgentRunInput } from "./freestyle.js";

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

app.post<{ Body: CreatePreviewInput }>("/preview", async (req, reply) => {
  if (!freestyleEnabled()) {
    return reply.code(503).send({ error: "FREESTYLE_API_KEY unset — preview disabled" });
  }
  try {
    const result = await createPreview(req.body ?? {});
    return { previewUrl: result.previewUrl, id: result.id, vmId: result.vmId };
  } catch (err) {
    req.log.error(err, "createPreview failed");
    return reply.code(502).send({ error: (err as Error).message });
  }
});

app.get<{ Params: { id: string } }>("/preview/:id/status", async (req, reply) => {
  const status = getStatus(req.params.id);
  if (!status) return reply.code(404).send({ error: "unknown preview id (no provisioning tracked)" });
  return {
    id: status.id, vmId: status.vmId,
    state: status.state, ready: status.state === "ready", log: status.log, error: status.error,
  };
});

// #308 warm-VM reuse: is a previously-provisioned VM still alive (reusable)?
app.get<{ Params: { id: string } }>("/preview/:id/alive", async (req, reply) => {
  if (!freestyleEnabled()) return reply.code(503).send({ error: "preview disabled" });
  try {
    return await vmAlive(req.params.id);
  } catch (err) {
    return reply.code(502).send({ error: (err as Error).message });
  }
});

app.post<{ Params: { id: string }; Body: { branch?: string; message?: string; gitToken?: string } }>(
  "/preview/:id/commit-push",
  async (req, reply) => {
    if (!freestyleEnabled()) return reply.code(503).send({ error: "preview disabled" });
    const branch = req.body?.branch || "preview";
    const message = req.body?.message || "Preview changes";
    try {
      return await commitPush(req.params.id, { branch, message, gitToken: req.body?.gitToken });
    } catch (err) {
      req.log.error(err, "commitPush failed");
      return reply.code(502).send({ error: (err as Error).message });
    }
  },
);

// One-shot command runner for the migration stages (Transfer/Codemod/Deploy): clone + run an
// ordered command list in an ephemeral VM, return each command's output. Synchronous — the whole
// job runs before the response (the caller uses a long HTTP timeout).
app.post<{ Body: RunCommandsInput }>("/exec", async (req, reply) => {
  if (!freestyleEnabled()) return reply.code(503).send({ error: "preview disabled" });
  try {
    return await runCommands(req.body ?? ({} as RunCommandsInput));
  } catch (err) {
    req.log.error(err, "runCommands failed");
    return reply.code(502).send({ error: (err as Error).message });
  }
});

// Agentic spec-writer turn (atlas #478): run the Claude Agent SDK inside a Freestyle VM and return
// its result. Synchronous (one turn) — the caller uses a long HTTP timeout, like /exec. Secrets
// (Anthropic key, git/tracker tokens) travel in the JSON body, not the URL/logs. This is the
// Freestyle agent path that supersedes the E2B `claude -p` route for spec runs.
app.post<{ Body: AgentRunInput }>("/agent/run", async (req, reply) => {
  if (!freestyleEnabled()) return reply.code(503).send({ error: "FREESTYLE_API_KEY unset — agent disabled" });
  try {
    return await runAgentTurn(req.body ?? ({} as AgentRunInput));
  } catch (err) {
    req.log.error(err, "runAgentTurn failed");
    return reply.code(502).send({ error: (err as Error).message });
  }
});

app.delete<{ Params: { id: string } }>("/preview/:id", async (req, reply) => {
  if (!freestyleEnabled()) return reply.code(503).send({ error: "preview disabled" });
  try {
    await teardownPreview(req.params.id);
    return { deleted: true, id: req.params.id };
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
