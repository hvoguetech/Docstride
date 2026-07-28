/**
 * Minimal LCS line diff for review/preview UIs (atlas #446). Returns a flat list of lines tagged
 * context / add / del — enough to render a unified diff for a proposed spec change before applying.
 */
export type DiffLine = { t: 'ctx' | 'add' | 'del'; s: string };

export function lineDiff(a: string, b: string): DiffLine[] {
  const al = a.split('\n');
  const bl = b.split('\n');
  const m = al.length;
  const n = bl.length;
  const dp: number[][] = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0));
  for (let i = m - 1; i >= 0; i--) for (let j = n - 1; j >= 0; j--)
    dp[i][j] = al[i] === bl[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out: DiffLine[] = [];
  let i = 0; let j = 0;
  while (i < m && j < n) {
    if (al[i] === bl[j]) { out.push({ t: 'ctx', s: al[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { out.push({ t: 'del', s: al[i] }); i++; }
    else { out.push({ t: 'add', s: bl[j] }); j++; }
  }
  while (i < m) { out.push({ t: 'del', s: al[i] }); i++; }
  while (j < n) { out.push({ t: 'add', s: bl[j] }); j++; }
  return out;
}
