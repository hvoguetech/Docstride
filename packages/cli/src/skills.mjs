// Fetch the repo's skills from the platform and write each as <claude>/skills/<slug>/SKILL.md.
// Skills are inert markdown, so this needs no consent. Central management means the platform is
// the source of truth: we overwrite on re-run (reporting created vs updated) to keep them in sync.

import { mkdir, writeFile, readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { listSkills, getSkill } from './api.mjs';
import { renderSkillMd } from './render.mjs';
import { info, ok, warn, c } from './util.mjs';

export async function installSkills({ apiBase, owner, repo, key, claudeDir, dryRun }) {
  info(`Fetching skills for ${c.bold(`${owner}/${repo}`)} from ${c.dim(apiBase)}…`);
  const summaries = await listSkills(apiBase, owner, repo, key);
  if (!summaries.length) {
    warn('No active skills are published for this repo yet.');
    return { created: 0, updated: 0, total: 0 };
  }

  const skillsRoot = join(claudeDir, 'skills');
  let created = 0;
  let updated = 0;

  for (const s of summaries) {
    const full = await getSkill(apiBase, owner, repo, s.slug, key);
    const md = renderSkillMd(full.name, full.description, full.body);
    const dir = join(skillsRoot, s.slug);
    const file = join(dir, 'SKILL.md');

    let existing = null;
    try { existing = await readFile(file, 'utf8'); } catch { /* new file */ }

    if (existing === md) {
      ok(`${c.dim('unchanged')} ${s.slug}`);
      continue;
    }
    const verb = existing == null ? 'create' : 'update';
    if (dryRun) {
      ok(`${c.dim(`would ${verb}`)} skills/${s.slug}/SKILL.md ${c.dim(`— ${s.description}`)}`);
    } else {
      await mkdir(dir, { recursive: true });
      await writeFile(file, md, 'utf8');
      ok(`${verb === 'create' ? c.green('created') : c.yellow('updated')} skills/${s.slug}/SKILL.md`);
    }
    if (existing == null) created += 1; else updated += 1;
  }

  return { created, updated, total: summaries.length };
}
