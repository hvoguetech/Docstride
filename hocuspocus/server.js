// Atlas real-time collaborative-editing backend (atlas #602, epic #597 Phase 1).
//
// A Hocuspocus (Yjs) websocket server. Browsers connect with `documentName = <doc id>` and a token
// the Atlas API minted via POST /documents/{id}/collab-token — a short-lived HS256 JWT signed with
// the SHARED JWT_SECRET, carrying { type:"collab", sub:<user>, doc:<doc id>, name, role }. We verify
// it, pin the connection to that one document, and relay Yjs updates + awareness (live cursors)
// between peers.
//
// Durability model: this server keeps the live Y.Doc in memory only (no DB). The connected client
// debounce-snapshots the markdown to a DocumentRevision through the API (single durable history), and
// re-seeds the editor from that revision when a fresh session opens with an empty doc. So losing this
// process loses no committed content — only the transient in-flight CRDT state.

import { Server } from '@hocuspocus/server';
import jwt from 'jsonwebtoken';

const PORT = Number(process.env.PORT || 3000);
// The Atlas API signs collab tokens with its JWT_SECRET; we verify with the same value, injected here
// as COLLAB_JWT_SECRET (falls back to JWT_SECRET if that's what the env provides).
const SECRET = process.env.COLLAB_JWT_SECRET || process.env.JWT_SECRET || '';

if (!SECRET) {
  console.warn('[hocuspocus] no COLLAB_JWT_SECRET set — every connection will be rejected until it is configured');
}

const server = Server.configure({
  port: PORT,

  // AuthN + AuthZ: verify the collab JWT and pin it to the requested document.
  async onAuthenticate({ token, documentName }) {
    if (!SECRET) throw new Error('collaboration is not configured');
    let claims;
    try {
      claims = jwt.verify(token, SECRET, { algorithms: ['HS256'] });
    } catch (err) {
      throw new Error('invalid or expired collaboration token');
    }
    if (claims.type !== 'collab') throw new Error('wrong token type');
    // The token is scoped to ONE document — a token for doc A cannot open doc B's room.
    if (String(claims.doc) !== String(documentName)) throw new Error('token does not grant this document');
    // A viewer-role token joins read-only (awareness only, no writes).
    const readOnly = claims.role && claims.role !== 'editor';
    return {
      user: { id: claims.sub, name: claims.name || 'anon', role: claims.role || 'editor' },
      readOnly,
    };
  },

  // Plain HTTP hits (Railway healthcheck) — everything else is a websocket upgrade Hocuspocus handles.
  async onRequest({ request, response }) {
    if (request.url === '/healthz' || request.url === '/') {
      response.writeHead(200, { 'Content-Type': 'application/json' });
      response.end(JSON.stringify({ status: 'ok', service: 'atlas-hocuspocus' }));
      // Hocuspocus convention: REJECT with null to stop its default handler — resolving lets it write
      // its own response too, which throws ERR_HTTP_HEADERS_SENT and crashes the process (a load
      // balancer health-checking every few seconds turned that into a crash loop).
      throw null;
    }
    // Anything else that isn't a websocket upgrade: 404, and stop the default handler the same way.
    response.writeHead(404);
    response.end('not found');
    throw null;
  },

  async onConnect({ documentName, context }) {
    console.log(`[hocuspocus] connect doc=${documentName} user=${context?.user?.name}`);
  },
});

server.listen();
console.log(`[hocuspocus] listening on :${PORT}`);
