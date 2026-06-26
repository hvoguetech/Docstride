import { docs } from 'collections/server';
import { loader } from 'fumadocs-core/source';

// baseUrl is '/' because Next's `basePath: '/docs'` (next.config.mjs) already
// mounts the whole app under /docs — the doc routes live at the app root.
export const source = loader({
  baseUrl: '/',
  source: docs.toFumadocsSource(),
});
