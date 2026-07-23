// `ros bundle` — snapshot a repo's live skills into the package's own assets/skills/ so the
// folder becomes self-contained: it can later be installed offline (via `ros init --offline`)
// or published to npm with the skills baked in. Fetches from the same API `init` uses.

import { mkdir, writeFile, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { listSkills, getSkill } from './api.mjs';
import { renderSkillMd } from './render.mjs';
import { BUNDLED_SKILLS } from './paths.mjs';
import { info, ok, warn, c } from './util.mjs';

export async function bundleSkills({ apiBase, owner, repo, key, dryRun }) {
  info(`Snapshotting skills for ${c.bold(`${owner}/${repo}`)} from ${c.dim(apiBase)} into the package…`);
  const summaries = await listSkills(apiBase, owner, repo, key);
  if (!summaries.length) {
    warn('No active skills to bundle.');
    return { count: 0 };
  }

  if (dryRun) {
    for (const s of summaries) ok(`${c.dim('would bundle')} assets/skills/${s.slug}/SKILL.md`);
    return { count: summaries.length };
  }

  // Fresh snapshot: drop any previously-bundled skills so ones removed upstream don't linger.
  await rm(BUNDLED_SKILLS, { recursive: true, force: true });
  await mkdir(BUNDLED_SKILLS, { recursive: true });

  for (const s of summaries) {
    const full = await getSkill(apiBase, owner, repo, s.slug, key);
    const dir = join(BUNDLED_SKILLS, s.slug);
    await mkdir(dir, { recursive: true });
    await writeFile(join(dir, 'SKILL.md'), renderSkillMd(full.name, full.description, full.body), 'utf8');
    ok(`bundled assets/skills/${s.slug}/SKILL.md`);
  }

  // Provenance so `ros init --offline` can report where the bundle came from.
  const manifest = { owner, repo, skills: summaries.map((s) => s.slug) };
  await writeFile(join(BUNDLED_SKILLS, 'bundle.json'), `${JSON.stringify(manifest, null, 2)}\n`, 'utf8');
  ok(`wrote assets/skills/bundle.json (${summaries.length} skill(s))`);
  return { count: summaries.length };
}
