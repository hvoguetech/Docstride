// Client-side replica of the API's `render_skill_md` (apps/api/app/models/skill.py) so the
// on-disk SKILL.md we write is byte-for-byte what the platform materializes into agent sandboxes.

export function renderSkillMd(name, description, body) {
  const esc = (v) => (v || '').replace(/\n/g, ' ').trim().replace(/"/g, '\\"');
  return (
    '---\n' +
    `name: "${esc(name)}"\n` +
    `description: "${esc(description)}"\n` +
    '---\n\n' +
    `${(body || '').trim()}\n`
  );
}
