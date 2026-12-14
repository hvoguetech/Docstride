/**
 * Human "when" for a timestamp: a compact relative label (`rel`) + the full local datetime (`abs`,
 * for a hover title) — GitHub-style. Guards absent/invalid dates by returning empty strings.
 */
export function relativeTime(iso: string | null | undefined): { rel: string; abs: string } {
  if (!iso) return { rel: '', abs: '' };
  const d = new Date(iso);
  if (isNaN(d.getTime())) return { rel: '', abs: '' };
  const abs = d.toLocaleString();
  const secs = Math.floor((Date.now() - d.getTime()) / 1000);
  let rel: string;
  const unit = (n: number, one: string) => `${n} ${one}${n !== 1 ? 's' : ''} ago`;
  if (secs < 45) rel = 'just now';
  else if (secs < 3600) rel = unit(Math.max(1, Math.floor(secs / 60)), 'min');
  else if (secs < 86400) rel = unit(Math.floor(secs / 3600), 'hr');
  else if (secs < 2592000) rel = unit(Math.floor(secs / 86400), 'day');
  else rel = d.toLocaleDateString();
  return { rel, abs };
}
