// `ros bundle` — snapshot a repo's skills into the package's own assets/skills/ so the folder
// becomes self-contained: it can be installed offline (`ros init --offline`), zipped, or published
// with the skills baked in. Two sources:
//   • the live platform API (owner/repo/key) — always current, needs network + an agent key.
//   • a local skills directory (`--from <dir>`, a `.claude/skills`-style tree of <slug>/SKILL.md)
//     — needs no key or network, so an offline zip can be built anywhere (CI / air-gapped).

import { mkdir, writeFile, rm, readdir, readFile, stat } from 'node:fs/promises';
import { join } from 'node:path';
import { listSkills, getSkill } from './api.mjs';
import { renderSkillMd } from './render.mjs';
import { BUNDLED_SKILLS } from './paths.mjs';
import { info, ok, warn, c } from './util.mjs';

export async function bundleSkills({ apiBase, owner, repo, key, from, dryRun }) {
  return from
    ? bundleFromDir({ from, dryRun })
    : bundleFromApi({ apiBase, owner, repo, key, dryRun });
}

async function resetBundleDir() {
  // Fresh snapshot: drop any previously-bundled skills so ones removed upstream don't linger.
  await rm(BUNDLED_SKILLS, { recursive: true, force: true });
  await mkdir(BUNDLED_SKILLS, { recursive: true });
}

async function writeManifest(manifest) {
  await writeFile(join(BUNDLED_SKILLS, 'bundle.json'), `${JSON.stringify(manifest, null, 2)}\n`, 'utf8');
}

async function bundleFromApi({ apiBase, owner, repo, key, dryRun }) {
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
  await resetBundleDir();
  for (const s of summaries) {
    const full = await getSkill(apiBase, owner, repo, s.slug, key);
    const dir = join(BUNDLED_SKILLS, s.slug);
    await mkdir(dir, { recursive: true });
    await writeFile(join(dir, 'SKILL.md'), renderSkillMd(full.name, full.description, full.body), 'utf8');
    ok(`bundled assets/skills/${s.slug}/SKILL.md`);
  }
  await writeManifest({ owner, repo, skills: summaries.map((s) => s.slug) });
  ok(`wrote assets/skills/bundle.json (${summaries.length} skill(s))`);
  return { count: summaries.length };
}

/** Bundle from a local <dir> of <slug>/SKILL.md files (already in the platform's SKILL.md format,
 *  so they're copied byte-for-byte). No API key or network required. */
async function bundleFromDir({ from, dryRun }) {
  info(`Snapshotting skills from ${c.bold(from)} into the package…`);
  let entries;
  try {
    entries = await readdir(from, { withFileTypes: true });
  } catch {
    warn(`Cannot read skills directory: ${from}`);
    return { count: 0 };
  }
  const slugs = [];
  for (const e of entries) {
    if (!e.isDirectory()) continue;
    try {
      await stat(join(from, e.name, 'SKILL.md'));
      slugs.push(e.name);
    } catch {
      /* directory without a SKILL.md — skip */
    }
  }
  if (!slugs.length) {
    warn(`No <slug>/SKILL.md skills found under ${from}.`);
    return { count: 0 };
  }
  if (dryRun) {
    for (const s of slugs) ok(`${c.dim('would bundle')} assets/skills/${s}/SKILL.md`);
    return { count: slugs.length };
  }
  await resetBundleDir();
  for (const slug of slugs) {
    const body = await readFile(join(from, slug, 'SKILL.md'), 'utf8');
    const dir = join(BUNDLED_SKILLS, slug);
    await mkdir(dir, { recursive: true });
    await writeFile(join(dir, 'SKILL.md'), body, 'utf8');
    ok(`bundled assets/skills/${slug}/SKILL.md`);
  }
  await writeManifest({ source: from, skills: slugs });
  ok(`wrote assets/skills/bundle.json (${slugs.length} skill(s))`);
  return { count: slugs.length };
}
