/**
 * Images uploaded into issue text (the "/" menu's Insert media…) point at the API's attachment download
 * path (`/api/v1/repos/{owner}/{repo}/attachments/{id}/download`), which needs the signed-in person's
 * token — a plain <img src> can't send it. These helpers fetch such an image with the token and show it
 * from a local blob URL. The text keeps the stable API path (never a blob or an expiring signed link).
 */
import { useEffect, type RefObject } from 'react';
import { API_URL, getToken } from '@/lib/use-api';

const cache = new Map<string, Promise<string | null>>();

export function isApiImage(src: string | null | undefined): src is string {
  return !!src && src.startsWith('/api/v1/');
}

/** A URL the browser can show for ``src``: itself, or (for an API path) a blob URL fetched with the token. */
export function authedSrc(src: string): Promise<string | null> {
  if (!isApiImage(src)) return Promise.resolve(src);
  let p = cache.get(src);
  if (!p) {
    p = fetch(`${API_URL}${src}`, { headers: { Authorization: `Bearer ${getToken() ?? ''}` } })
      .then((r) => (r.ok ? r.blob() : null))
      .then((b) => (b ? URL.createObjectURL(b) : null))
      .catch(() => null);
    cache.set(src, p);
    p.then((u) => { if (!u) cache.delete(src); });
  }
  return p;
}

/** Swap every API-path <img> under ``root`` for its fetched copy. Cheap to repeat (cached, and done ones
 * no longer match). */
export function hydrateAuthedImages(root: HTMLElement | null): void {
  if (!root) return;
  root.querySelectorAll<HTMLImageElement>('img[src^="/api/v1/"]').forEach((img) => {
    const src = img.getAttribute('src');
    if (!isApiImage(src)) return;
    img.removeAttribute('src');          // don't let the browser request the bare path from the web origin
    img.dataset.src = src;
    authedSrc(src).then((u) => { if (u) img.src = u; });
  });
}

/** For read surfaces built with dangerouslySetInnerHTML: re-runs after every commit (React may re-assert
 * the markup). */
export function useAuthedImages(ref: RefObject<HTMLElement | null>): void {
  useEffect(() => { hydrateAuthedImages(ref.current); });
}
