'use client';

/**
 * "Getting started" template documents (atlas — doc editor v2). Real, ready-to-open documents that
 * explain the block editor by USING it — every callout, heading, list, code block and link below
 * renders exactly as it will when the reader opens the doc, and doubles as a live example of the
 * feature it describes. Seeded on demand from the Documents surface (In-app templates), so any
 * workspace — new or existing — can add them with one click.
 *
 * Content is plain markdown, so the same docs read correctly in the editor, on the read surface, and
 * to an agent. `seedGettingStartedDocs` creates each via the existing workspace document-create
 * endpoint, skipping any whose title already exists (so it's safe to click twice).
 */

import { apiFetch } from '@/lib/use-api';
import { renderMarkdown } from '@/lib/render-markdown';

export interface StarterDoc {
  title: string;
  markdown: string;
}

const WELCOME = `Welcome — this workspace is where your team writes the specs, docs and knowledge that your agents build from.

> [!TIP] This whole page is editable. Click the **Edit** button (top right), then click anywhere and start typing. Nothing you do here is permanent until you press **Done**.

## What lives here

- **Documents** like this one — product specs, standards, research, runbooks.
- **Comments & approvals** — highlight any text to leave a comment; ask reviewers to approve before a doc is locked.
- **An AI assistant** — the chat on the right can draft, refine and answer questions about the doc you're looking at.

## Three ways to write a doc

1. **Type it yourself** — this is a full block editor: press \`/\` for a menu of blocks, or just write.
2. **Start from a file** — use **Upload** on the Documents page to bring in a Markdown or Word file.
3. **Ask the assistant** — describe what you want in the chat and it drafts a first version for you to review.

## Next: learn the editor

We added a few short guides alongside this one:

- **Editing basics** — click-to-edit, the \`/\` menu, the highlight toolbar, and the line handle.
- **Blocks & formatting** — every block type, with a live example of each.
- **Writing with the AI assistant** — how the assistant proposes changes and how approvals work.

> [!NOTE] These guides are ordinary documents — feel free to edit, rename or delete them once your team is comfortable.`;

const EDITING_BASICS = `Everything on a document page is editable in place — there's no separate "edit screen". This guide covers the four ways to add and change content.

> [!TIP] Press **Edit** (top right) to start. A small hint at the bottom of the page confirms you're editing; your changes autosave as a draft and go live when you press **Done**.

## 1. Click anywhere and type

Put your cursor where you want and write. Selecting an existing word and typing replaces it, exactly like any document you've used.

## 2. Press \`/\` for the block menu

Type \`/\` on an empty line (or after a space) to open the block menu. Keep typing to filter — \`/head\`, \`/table\`, \`/todo\`, \`/callout\` — then press **Enter** or click to insert. Use it for headings, lists, to-do lists, tables, quotes, code, dividers, images and callouts.

## 3. Highlight text to format it

Select any text and a small toolbar appears above it: **bold**, *italic*, ~~strikethrough~~, inline \`code\`, and links. The same toolbar can turn a line into a heading, list or quote — and it carries **Comment** (leaves a note anchored to exactly that text) and **Add to chat** (sends the selection to the assistant).

## 4. Use the line handle

Hover the left edge of any block and two controls appear:

- **+** — add a new block right below. It opens the same block menu \`/\` does, so you choose *what* to add.
- **⠿** — **drag it** to move the block somewhere else in the doc, or click it for block actions: *turn into* another type, *duplicate*, *move up / down*, *delete*, and — inside a table — row and column actions.

## Markdown shortcuts

If you think in Markdown, the editor understands it as you type:

| You type | You get |
| --- | --- |
| \`# \` | Heading 1 |
| \`## \` | Heading 2 |
| \`- \` | Bulleted list |
| \`1. \` | Numbered list |
| \`> \` | Quote |
| \`\\\`\\\`\\\`\` | Code block |
| \`---\` | Divider |

> [!SUCCESS] That's the whole editor. When you're done, press **Done** — your changes are saved as a new version, and the assistant and any agents immediately see the updated content.`;

const BLOCKS = `A reference for every block the editor supports. Open this doc in **Edit** mode to see how each one is made — or copy any block with the ⠿ handle.

## Headings

Use headings to structure a doc. Heading 1 for the title of a section, Heading 2 and 3 for what's inside it. The outline rail on the left of every doc is built from your headings.

## Text, emphasis and code

Regular paragraphs carry the body of your doc. Inline you can use **bold** for emphasis, *italic* for terms, and \`inline code\` for names, flags and values. Add [links](https://example.com) to anything on the web or another doc.

## Lists

Bulleted, for unordered points:

- Context the reader needs
- A decision and its rationale
- An open question

Numbered, for steps in order:

1. Draft the spec
2. Request review
3. Ship once approved

To-do lists, for work that gets checked off:

- [x] Draft the field reference
- [ ] Get it reviewed

## Tables

Tables are for anything with columns — field references, option matrices, comparisons. **Tab** moves to the next cell and adds a row when you reach the end; the ⠿ handle's *Table* submenu inserts and deletes rows and columns.

| Field | Type | Required |
| --- | :-: | --- |
| id | uuid | yes |
| name | string | no |

## Quotes

> Use a quote to set apart a definition, a principle, or something someone said.

## Code blocks

Fenced code keeps formatting and monospacing:

\`\`\`
POST /workspaces/{slug}/documents/{id}/revisions
{ "content_text": "…", "draft": true }
\`\`\`

## Callouts

Callouts pull the eye to something important. There are six styles:

> [!NOTE] A neutral aside — extra context that's good to know.

> [!INFO] Information the reader should notice.

> [!TIP] A helpful shortcut or best practice.

> [!SUCCESS] Confirmation that something is done or correct.

> [!WARNING] Something to be careful about.

> [!DANGER] A destructive or irreversible action.

## Dividers

Use a divider to separate major parts of a long doc.

---

That's every block. Insert any of them with the \`/\` menu or the **+** line handle.`;

const AI = `Every document has an AI assistant in the right-hand rail. It reads the document you're looking at and can help you write it — but it never changes anything on its own.

> [!INFO] The assistant **proposes**, a human **approves**. That separation is deliberate: it keeps a person accountable for what ships, while letting the assistant do the heavy lifting.

## What you can ask

- **Draft it** — "Write a first version of this spec for a notifications service."
- **Refine it** — "Tighten the goals section and add acceptance criteria."
- **Interrogate it** — "What's ambiguous here? What would an engineer ask?"

## How a change lands

1. You ask for a change in the chat.
2. The assistant replies with a **proposed edit** — shown as a diff (what's removed, what's added).
3. You review it and click **Apply**. Only then is a new version created.

## Comments and suggestions

While reading, **highlight any text** to:

- **Add a comment** — anchored right to that text, so reviewers discuss it in context.
- **Add to chat** — send the quote to the assistant as a reference for your next question.

A teammate can also propose a wording change as a **suggestion**, which shows up inline as an Approve / Reject card.

## Approvals and versions

When a doc is ready, use **Request review** (in the people menu, top right) to ask specific people to approve it. Once everyone approves, the doc is **locked** as an approved version — and the rail gains readiness, context and run tabs for what happens next.

> [!TIP] Because every version is plain markdown, the assistant and your build agents always read exactly what a person wrote and approved — nothing is lost in translation.`;

export const GETTING_STARTED_DOCS: StarterDoc[] = [
  { title: 'Welcome — start here', markdown: WELCOME },
  { title: 'Editing basics', markdown: EDITING_BASICS },
  { title: 'Blocks & formatting', markdown: BLOCKS },
  { title: 'Writing with the AI assistant', markdown: AI },
];

interface DocRef { id: string; title: string }

// Create the getting-started docs in a workspace, skipping any whose title already exists (so it's
// safe to run more than once). Returns the id of the "Welcome" doc (created or pre-existing) to open,
// or null if nothing could be created.
export async function seedGettingStartedDocs(slug: string): Promise<string | null> {
  // Best-effort existing-title map so a second click doesn't duplicate.
  const existing = new Map<string, string>();
  try {
    const resp = await apiFetch<{ documents?: DocRef[] } | DocRef[]>(`/workspaces/${slug}/documents`);
    const list = Array.isArray(resp) ? resp : (resp?.documents ?? []);
    for (const d of list) if (d?.title) existing.set(d.title.trim().toLowerCase(), d.id);
  } catch { /* fall through — we'll just create them */ }

  let welcomeId: string | null = null;
  for (const doc of GETTING_STARTED_DOCS) {
    const key = doc.title.trim().toLowerCase();
    const already = existing.get(key);
    if (already) {
      if (doc === GETTING_STARTED_DOCS[0]) welcomeId = already;
      continue;
    }
    try {
      const created = await apiFetch<{ id: string }>(`/workspaces/${slug}/documents`, {
        method: 'POST',
        body: JSON.stringify({
          title: doc.title,
          content_text: doc.markdown,
          content_html: renderMarkdown(doc.markdown),
          content_json: { type: 'doc', format: 'markdown', source: doc.markdown },
          summary: 'Getting-started guide',
        }),
      });
      if (doc === GETTING_STARTED_DOCS[0]) welcomeId = created.id;
    } catch { /* skip this one; keep going */ }
  }
  return welcomeId;
}
