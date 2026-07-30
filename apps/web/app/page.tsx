import type { Metadata } from 'next';
import Link from 'next/link';
import { Instrument_Serif, IBM_Plex_Mono } from 'next/font/google';
import {
  ArrowRight,
  ShieldCheck,
  GitPullRequest,
  FileText,
  Bot,
  Activity,
  Repeat,
  Coins,
  AlertTriangle,
  ListChecks,
  LineChart,
  Boxes,
  CheckCircle2,
} from 'lucide-react';
import { getCurrentUser } from '@/lib/auth';
import { HeroPlayer } from '@/components/hero/hero-player';

export const metadata: Metadata = {
  title: 'Ramanaos — spec-driven development, run by agents',
  description:
    'Ramanaos turns specs into software with AI coding agents you can trust: every run traced, loops and token-burn detected, and a human accountable on every close.',
};

// Public marketing landing page at `/`. Server-rendered (SEO + auth-aware nav); the
// animated hero is a dependency-free Canvas client island (HeroPlayer).
//
// Design: "The Spec Ledger" — the page reads like the product's own artifact: a numbered
// spec document with receipts. Instrument Serif display + IBM Plex Mono annotations over
// a drafting-grid ink background. Two-temperature palette: warm copper for the human/spec
// side, cool indigo/teal reserved for the agent machinery (hero canvas). Deliberately
// always-dark with explicit colors, independent of the in-app theme.

const displaySerif = Instrument_Serif({
  weight: '400',
  style: ['normal', 'italic'],
  subsets: ['latin'],
  variable: '--font-display',
});

const specMono = IBM_Plex_Mono({
  weight: ['400', '500'],
  subsets: ['latin'],
  variable: '--font-mono-spec',
});

const INK_CARD = 'bg-white/[0.03]';

const PROBLEMS = [
  {
    icon: AlertTriangle,
    problem: 'LLM hallucinations',
    answer: 'Grounded in your spec',
    body: 'Agents work against approved spec sections and acceptance criteria — not vibes. No spec, no build.',
  },
  {
    icon: Coins,
    problem: 'Burning tokens',
    answer: 'Cost & token analytics',
    body: 'Per-run tokens, cost and cache-hit — by model, over any window. You see the spend, not a surprise bill.',
  },
  {
    icon: Repeat,
    problem: 'Rework & loops',
    answer: 'Loop / churn detection',
    body: 'We flag a run stuck failing the same way — generate → test → fail — so a human steps in before it burns the afternoon.',
  },
  {
    icon: ListChecks,
    problem: 'Escaped defects & noncompliance',
    answer: 'Acceptance criteria gate the close',
    body: 'Nothing closes until every criterion is met with evidence — or a human explicitly waives it.',
  },
];

const STEPS = [
  {
    icon: FileText,
    title: 'Write the spec',
    body: 'Break work into spec sections and acceptance criteria. A human approves it to agent-ready.',
  },
  {
    icon: Bot,
    title: 'Agents claim & build',
    body: 'Agents claim an issue, implement against the spec, and every step is captured as a traced run.',
  },
  {
    icon: GitPullRequest,
    title: 'Traceable PRs & commits',
    body: 'Each run links the commit and PR that shipped it — the timeline, not a guess.',
  },
  {
    icon: ShieldCheck,
    title: 'Human close-gate',
    body: 'Criteria met with evidence, then a person reviews and closes. Accountability never leaves a human.',
  },
];

const FEATURES = [
  {
    icon: LineChart,
    title: 'Run analytics',
    body: 'Outcome mix, attempts-per-issue, cost and cache-hit by model, turns-per-run — the health of your agent fleet at a glance.',
  },
  {
    icon: Repeat,
    title: 'Loop & churn detection',
    body: 'An advisory “likely looping” signal driven by the same failure recurring — with the evidence, never a black box.',
  },
  {
    icon: FileText,
    title: 'Spec-driven documents',
    body: 'Living specs with sections, acceptance criteria and human-gated readiness — the source of truth agents build from.',
  },
  {
    icon: Activity,
    title: 'Full run traceability',
    body: 'Event-by-event timelines, replay, and side-by-side run diffs. See exactly what an agent did, and why.',
  },
  {
    icon: Boxes,
    title: 'Agent fleet',
    body: 'A live view of every running agent — what it claimed, its status, and whether a lock has gone stale.',
  },
  {
    icon: GitPullRequest,
    title: 'Releases & scope-lock',
    body: 'Group work into releases and freeze scope when it matters, so a shipping window stays a shipping window.',
  },
];

/** Mono spec-section eyebrow: `§ 01 —— LABEL` */
function Eyebrow({ n, children }: { n: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-3 text-[11px] uppercase tracking-[0.22em] [font-family:var(--font-mono-spec)]">
      <span className="text-[#e8946a]">§ {n}</span>
      <span className="h-px w-10 bg-[#e8946a]/40" />
      <span className="text-white/50">{children}</span>
    </div>
  );
}

export default async function LandingPage() {
  let user: Awaited<ReturnType<typeof getCurrentUser>> = null;
  try {
    user = await getCurrentUser();
  } catch {
    // API unreachable / no session — render the public page anyway.
  }

  return (
    <div
      className={`${displaySerif.variable} ${specMono.variable} min-h-screen bg-[#050508] text-[#ece7dd] antialiased`}
      style={{
        // Drafting-paper hairline grid, faint enough to read as texture.
        backgroundImage:
          'linear-gradient(rgba(236,231,221,0.028) 1px, transparent 1px), linear-gradient(90deg, rgba(236,231,221,0.028) 1px, transparent 1px)',
        backgroundSize: '80px 80px',
      }}
    >
      {/* Nav */}
      <header className="sticky top-0 z-50 border-b border-white/10 bg-[#050508]/80 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-[#e8946a]/40 bg-[#c2571f]/15 text-lg leading-none text-[#f0b28a] [font-family:var(--font-display)]">
              R
            </div>
            <span className="text-sm font-medium uppercase tracking-[0.24em] text-[#f4efe6] [font-family:var(--font-mono-spec)]">
              Ramanaos
            </span>
          </div>
          <nav className="hidden items-center gap-8 text-sm text-white/70 md:flex">
            <a href="#how" className="transition-colors hover:text-[#f0b28a]">How it works</a>
            <a href="#features" className="transition-colors hover:text-[#f0b28a]">Platform</a>
            <a href="#accountability" className="transition-colors hover:text-[#f0b28a]">Accountability</a>
            <a href="/user-guide.html" className="transition-colors hover:text-[#f0b28a]">Docs</a>
          </nav>
          <div className="flex items-center gap-3 text-sm">
            {user ? (
              <Link
                href="/builder"
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#cf6d3d] px-4 py-2 font-semibold text-[#190c05] transition-colors hover:bg-[#e07f4e]"
              >
                Open app <ArrowRight className="h-4 w-4" />
              </Link>
            ) : (
              <>
                <Link href="/login" className="text-white/80 transition-colors hover:text-white">
                  Sign in
                </Link>
                <Link
                  href="/register"
                  className="rounded-lg bg-[#cf6d3d] px-4 py-2 font-semibold text-[#190c05] transition-colors hover:bg-[#e07f4e]"
                >
                  Start free
                </Link>
              </>
            )}
          </div>
        </div>
      </header>

      {/* Hero */}
      <section className="mx-auto max-w-6xl px-6 pt-10">
        <HeroPlayer />
      </section>

      {/* Capability strip — reads like a trace line */}
      <section className="mx-auto max-w-6xl px-6 pt-8">
        <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-white/10 bg-white/10 md:grid-cols-4">
          {[
            'Every run traced',
            'Loop & token-burn detection',
            'Specs → criteria → PRs',
            'Human close-gate on every issue',
          ].map((t, i) => (
            <div
              key={t}
              className="flex items-center gap-2.5 bg-[#08070c] px-4 py-3 text-[13px] text-white/75 [font-family:var(--font-mono-spec)]"
            >
              <span className="text-[10px] text-[#e8946a]/70">{String(i + 1).padStart(2, '0')}</span>
              <CheckCircle2 className="h-4 w-4 shrink-0 text-[#e8946a]" />
              {t}
            </div>
          ))}
        </div>
      </section>

      {/* § 01 — Problem → answer */}
      <section className="mx-auto max-w-6xl px-6 py-20">
        <Eyebrow n="01">Failure modes</Eyebrow>
        <h2 className="mt-5 max-w-3xl text-4xl font-normal tracking-tight text-[#f4efe6] [font-family:var(--font-display)] sm:text-5xl">
          The agent problems everyone hits —{' '}
          <em className="bg-gradient-to-r from-[#f0b28a] to-[#d97a4a] bg-clip-text italic text-transparent">
            solved at the source
          </em>
          .
        </h2>
        <p className="mt-4 max-w-2xl text-white/60">
          Coding agents are fast, but unsupervised they hallucinate, loop, and quietly burn
          budget. Ramanaos puts a spec, a trace, and a human between the agent and your codebase.
        </p>
        <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {PROBLEMS.map((p) => (
            <div
              key={p.answer}
              className={`rounded-2xl border border-white/10 ${INK_CARD} p-5 transition-colors hover:border-[#e8946a]/30`}
            >
              <p.icon className="h-6 w-6 text-[#e8946a]" />
              <p className="mt-4 text-[11px] uppercase tracking-[0.14em] text-white/40 line-through decoration-[#e8946a]/50 [font-family:var(--font-mono-spec)]">
                {p.problem}
              </p>
              <h3 className="mt-1 font-semibold text-[#f4efe6]">{p.answer}</h3>
              <p className="mt-2 text-sm text-white/60">{p.body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* § 02 — How it works */}
      <section id="how" className="border-y border-white/10 bg-white/[0.02]">
        <div className="mx-auto max-w-6xl px-6 py-20">
          <Eyebrow n="02">Method</Eyebrow>
          <h2 className="mt-5 text-4xl font-normal tracking-tight text-[#f4efe6] [font-family:var(--font-display)] sm:text-5xl">
            How it works
          </h2>
          <p className="mt-4 max-w-2xl text-white/60">
            A spec-driven loop from requirement to shipped code — with a human at the gate.
          </p>
          <div className="mt-10 grid gap-4 md:grid-cols-4">
            {STEPS.map((s, i) => (
              <div key={s.title} className="relative rounded-2xl border border-white/10 bg-[#08070c] p-6">
                <div className="flex items-end justify-between">
                  <span className="text-5xl leading-none text-[#e8946a]/30 [font-family:var(--font-display)]">
                    {i + 1}
                  </span>
                  <s.icon className="h-5 w-5 text-white/60" />
                </div>
                <h3 className="mt-4 font-semibold text-[#f4efe6]">{s.title}</h3>
                <p className="mt-2 text-sm text-white/60">{s.body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* § 03 — Features */}
      <section id="features" className="mx-auto max-w-6xl px-6 py-20">
        <Eyebrow n="03">Platform</Eyebrow>
        <h2 className="mt-5 text-4xl font-normal tracking-tight text-[#f4efe6] [font-family:var(--font-display)] sm:text-5xl">
          The platform beneath your agents
        </h2>
        <p className="mt-4 max-w-2xl text-white/60">
          Everything you need to run agents like a team you trust — visibility, guardrails, and
          receipts.
        </p>
        <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((f, i) => (
            <div
              key={f.title}
              className={`group rounded-2xl border border-white/10 ${INK_CARD} p-6 transition-colors hover:border-[#e8946a]/30`}
            >
              <div className="flex items-center justify-between">
                <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-[#e8946a]/25 bg-[#c2571f]/10 text-[#e8946a]">
                  <f.icon className="h-5 w-5" />
                </div>
                <span className="text-[10px] uppercase tracking-[0.18em] text-white/30 [font-family:var(--font-mono-spec)]">
                  F·{String(i + 1).padStart(2, '0')}
                </span>
              </div>
              <h3 className="mt-4 font-semibold text-[#f4efe6]">{f.title}</h3>
              <p className="mt-2 text-sm text-white/60">{f.body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* § 04 — Accountability differentiator */}
      <section id="accountability" className="relative overflow-hidden border-y border-white/10">
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-br from-[#c2571f]/15 via-transparent to-[#4f46e5]/10" />
        <div className="relative mx-auto max-w-4xl px-6 py-24 text-center">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#e8946a]/25 bg-[#c2571f]/10 px-3 py-1 text-[11px] font-medium uppercase tracking-[0.18em] text-[#e8946a] [font-family:var(--font-mono-spec)]">
            <ShieldCheck className="h-3.5 w-3.5" /> § 04 · The Ramanaos difference
          </span>
          <h2 className="mt-6 text-4xl font-normal tracking-tight text-[#f4efe6] [font-family:var(--font-display)] sm:text-6xl">
            Agents execute.{' '}
            <em className="bg-gradient-to-r from-[#f0b28a] to-[#d97a4a] bg-clip-text italic text-transparent">
              Humans stay accountable.
            </em>
          </h2>
          <p className="mx-auto mt-5 max-w-2xl text-white/65">
            Agents can draft specs, implement, and mark criteria met — with evidence. But
            approving a spec, waiving a criterion, and closing the work stay human-only. Every
            action is attributed, every close is earned. That&rsquo;s how you scale agents without
            losing the plot.
          </p>
        </div>
      </section>

      {/* Final CTA */}
      <section className="mx-auto max-w-6xl px-6 py-24 text-center">
        <h2 className="text-4xl font-normal tracking-tight text-[#f4efe6] [font-family:var(--font-display)] sm:text-5xl">
          Ship software with agents you can{' '}
          <em className="bg-gradient-to-r from-[#f0b28a] to-[#d97a4a] bg-clip-text italic text-transparent">
            trust
          </em>
          .
        </h2>
        <p className="mx-auto mt-4 max-w-xl text-white/60">
          Turn your specs into shipped code — traced, measured, and accountable.
        </p>
        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <Link
            href={user ? '/builder' : '/register'}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#cf6d3d] px-6 py-3 text-sm font-semibold text-[#190c05] shadow-sm transition-colors hover:bg-[#e07f4e]"
          >
            {user ? 'Open app' : 'Start free'} <ArrowRight className="h-4 w-4" />
          </Link>
          {!user && (
            <Link
              href="/login"
              className="inline-flex items-center rounded-lg border border-white/20 bg-white/5 px-6 py-3 text-sm font-semibold text-white transition-colors hover:bg-white/10"
            >
              Sign in
            </Link>
          )}
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-white/10">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-4 px-6 py-10 text-sm text-white/50 sm:flex-row">
          <div className="flex items-center gap-2">
            <div className="flex h-6 w-6 items-center justify-center rounded border border-[#e8946a]/40 bg-[#c2571f]/15 text-xs text-[#f0b28a] [font-family:var(--font-display)]">
              R
            </div>
            <span>Ramanaos — spec-driven development, run by agents.</span>
          </div>
          <div className="flex items-center gap-6">
            <a href="/user-guide.html" className="transition-colors hover:text-[#f0b28a]">Docs</a>
            <Link href="/login" className="transition-colors hover:text-[#f0b28a]">Sign in</Link>
            <Link href="/register" className="transition-colors hover:text-[#f0b28a]">Start free</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
