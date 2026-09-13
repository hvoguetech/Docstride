'use client';

/**
 * Product starter spec — the one visible spec a brand-new product is seeded with, so the Specs tab
 * opens on a document that explains the whole product model (specs, knowledge, review→approve→build)
 * instead of an empty tree. It's an ordinary authored spec (product_id set, no source_file), created
 * via the same workspace document-create endpoint the "New spec" button uses; the reader can edit,
 * rename or delete it. Companion to `seedGettingStartedDocs` (the workspace/docs-only counterpart).
 */

import { apiFetch } from '@/lib/use-api';
import { renderMarkdown } from '@/lib/render-markdown';

const STARTER_SPEC_TITLE = 'Start here — how this product works';

function starterSpecMarkdown(productName: string): string {
  const name = productName?.trim() || 'this product';
  return `Welcome to **${name}** — your product's home for the specs, knowledge and work that turn an idea into shipped software. This page is a *spec* (an editable product document); everything below explains how the pieces fit together.

> [!TIP] This page is editable. Press **Edit** (top right), change anything, then **Done**. It's an ordinary spec — rename or delete it once your team is settled.

## What a product is

A **product** organizes everything for one team or area: its specs, its knowledge base, its linked repositories and who can access them. A workspace can hold many products, and you switch between them from the left rail.

## Specs

**Specs** are the specification documents your team authors — like this one. A spec is where you write *what* you're building and *why*: goals, requirements, acceptance criteria, decisions.

1. **Draft** — write it yourself, or ask the AI assistant (right-hand rail) to draft a first version.
2. **Review** — use **Request review** to ask teammates to approve; highlight any text to comment in context.
3. **Approve & lock** — once approved, the spec is locked as an approved version that agents build from.

> [!INFO] The assistant **proposes**, a human **approves** — a person stays accountable for what ships.

## Knowledge

The **Knowledge** tab holds reference material you upload — existing docs, PDFs, standards, research. It's **read-only** context: the assistant uses it to ground the specs you write, but it isn't edited here. Upload anything that helps explain the product.

## Overview & Activity

- **Overview** — the product at a glance.
- **Activity** — a feed of what's changed: new specs, edits, reviews and approvals.

## Repositories

Link the product's **git repositories** so specs — and the agents that implement them — stay connected to the real code.

## How it all flows

> Context (knowledge) → **Spec** (authored & approved) → agents build → shipped software.

That's the loop this product is built around. Start by writing your first real spec, or ask the assistant to draft one from a short description.`;
}

// Create the product's starter spec (an authored doc homed on the product, landed in its root
// Documents folder — folder_id is derived server-side from product_id). Best-effort: returns the new
// doc's id to open, or null if it couldn't be created.
export async function seedProductStarterSpec(
  slug: string,
  productId: string,
  productName: string,
): Promise<string | null> {
  const markdown = starterSpecMarkdown(productName);
  try {
    const created = await apiFetch<{ id: string }>(`/workspaces/${slug}/documents`, {
      method: 'POST',
      body: JSON.stringify({
        title: STARTER_SPEC_TITLE,
        product_id: productId,
        content_text: markdown,
        content_html: renderMarkdown(markdown),
        content_json: { type: 'doc', format: 'markdown', source: markdown },
        summary: 'How this product works',
      }),
    });
    return created.id;
  } catch {
    return null;
  }
}
