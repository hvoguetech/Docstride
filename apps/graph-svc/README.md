# graph-svc — Atlas graph substrate (atlas #625/#626)

Atlas-owned, reproducible service backing the SpecOps graph. Per-tenant (one FalkorDB named graph per
`ws_<workspace_id>`); all protected routes require `X-Internal-Token`. Lightweight by design — because
extraction is LLM and queries are Cypher, it needs only FalkorDB + an OpenAI-compatible client +
networkx, not Semantica's heavy ML tree. (Semantica-the-library is an optional async enrichment layer
for entity-resolution / conflict / reasoning — see #629.)

## Endpoints
- `GET  /health`
- `POST /ingest` `{namespace, nodes[], edges[]}` — clear+rewrite the tenant's structural spine
- `POST /extract-terms` `{namespace, documents:[{id,text}]}` — LLM terms → Term nodes + MENTIONS edges
- `GET  /impact?namespace=&node_id=&max_depth=` — blast radius (downstream, grouped by type)
- `GET  /coverage?namespace=` — ACs w/o test, sections w/o AC, issues w/o PR, decisions w/o run
- `GET  /hotspots?namespace=&top_n=` — betweenness centrality (networkx)
- `GET  /stats?namespace=`

## Env
`FALKORDB_HOST` `FALKORDB_PORT` `GRAPH_SVC_TOKEN` `OPENAI_API_KEY` `OPENAI_BASE_URL` (→ LiteLLM proxy)
`OPENAI_EXTRACT_MODEL` `PORT` `WEB_CONCURRENCY`

## Deploy
Own Dockerfile + pinned rootDirectory `/apps/graph-svc` (like the other services):
`REF=origin/context-supply-chain-and-ui-fixes scripts/deploy.sh graph-svc`
