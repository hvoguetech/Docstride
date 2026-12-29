import type { Metadata } from 'next';
import Link from '@/components/app-link';
import { ArrowDown, ArrowRight, ArrowUpRight, ChevronDown } from 'lucide-react';
import { getCurrentUser } from '@/lib/auth';
import { SpecHandoff } from '@/components/landing/spec-handoff';
import { DecisionReview } from '@/components/landing/decision-review';
import { KnowledgeExample, SpecExample, DeliveryExample } from '@/components/landing/product-examples';
import styles from './landing.module.css';
import { APP_NAME, DocstrideGlyph } from '@/components/brand/docstride-logo';

export const metadata: Metadata = {
  title: `${APP_NAME} — write PRDs your agents can build from`,
  description: 'Brainstorm a spec with your agent in Claude Code or Antigravity, review it visually — text, mockups and diagrams — and submit once. The agent applies the review.',
};

const questions = [
  { question: 'Where does my agent run?', answer: 'Wherever you already work: Claude Code or Antigravity, from your terminal or editor. It reads your notes and code itself and talks to Docstride over MCP. Docstride holds the spec and the review, not your agent.' },
  { question: 'Can I start without a repository?', answer: 'Yes. Start with a spec. Connect code repositories when you are ready to link the plan to implementation.' },
  { question: 'Where do people review the work?', answer: 'Discuss and approve specs in the workspace, then follow agent runs and linked pull requests as implementation progresses.' },
  { question: 'Can I return to an earlier spec?', answer: 'Published versions stay available. Start from an earlier version and publish your changes as a new one.' },
];

function Brand() {
  return <Link href="/" className={styles.brand} aria-label={`${APP_NAME} home`}><span className={styles.mark} aria-hidden="true"><DocstrideGlyph size={23} /></span>{APP_NAME}</Link>;
}

export default async function LandingPage() {
  let user: Awaited<ReturnType<typeof getCurrentUser>> = null;
  try { user = await getCurrentUser(); } catch { /* The public page does not require an API session. */ }
  const appHref = user ? '/dashboard' : '/register';

  return (
    <div className={styles.page}>
      <a className={styles.skipLink} href="#main-content">Skip to content</a>
      <header className={styles.header}>
        <Brand />
        <nav className={styles.navigation} aria-label="Main navigation">
          <a href="#specs">Product</a><a href="#delivery">For teams</a><a href="/user-guide.html">Documentation<ArrowUpRight size={13} /></a>
        </nav>
        <div className={styles.navActions}>{!user && <Link href="/login" className={styles.signIn}>Sign in</Link>}<Link href={appHref} className={styles.navCta}>{user ? 'Open workspace' : 'Get started'}<ArrowUpRight size={15} /></Link></div>
      </header>

      <main id="main-content" tabIndex={-1}>
        <section className={styles.hero} aria-labelledby="hero-heading">
          <div className={styles.heroCopy}>
            <h1 id="hero-heading">Write PRDs<br />your agents can<br /><span>build from.</span></h1>
            <p>Brainstorm the spec with your agent in Claude Code or Antigravity. Review it here: comment on the text, the mockups and the diagrams, then submit once. The agent applies your review.</p>
            <div className={styles.heroActions}><Link href={appHref} className={styles.primaryButton}>{user ? 'Open your workspace' : 'Start a workspace'}<ArrowRight size={17} /></Link><a href="#knowledge" className={styles.textLink}>See how it works<ArrowDown size={15} /></a></div>
          </div>
          <div className={styles.heroExample}><SpecHandoff /></div>
        </section>

        <section id="knowledge" className={styles.knowledge} aria-labelledby="knowledge-heading">
          <div className={styles.sectionInner}>
            <div className={styles.sectionCopy}>
              <h2 id="knowledge-heading">Start with<br />what you know.</h2>
              <p>Bring customer research, product decisions, and technical context together. Give every spec a useful starting point.</p>
              <a className={styles.textLink} href="/user-guide.html">Explore product knowledge<ArrowUpRight size={15} /></a>
            </div>
            <KnowledgeExample />
          </div>
        </section>

        <section id="specs" className={styles.specs} aria-labelledby="specs-heading">
          <div className={styles.sectionInner}>
            <SpecExample />
            <div className={styles.sectionCopy}>
              <h2 id="specs-heading">Make the<br />intent clear.</h2>
              <p>Write the behavior you want and the criteria that matter. Work through the details in the document everyone builds from.</p>
              <ul className={styles.simpleList}><li>Rich text, tables, code, diagrams and HTML mockups</li><li>Acceptance criteria an agent can check its work against</li><li>A published version to refer back to</li></ul>
            </div>
          </div>
        </section>

        <section id="reviews" className={styles.reviews} aria-labelledby="reviews-heading">
          <div className={styles.sectionInner}>
            <div className={styles.sectionCopy}>
              <h2 id="reviews-heading">Review once.<br />The agent revises.</h2>
              <p>Point at anything — a line, a button in a mockup, a box in a diagram — and comment. Submit the whole review at once: your agent picks it up, proposes a revision, and you publish it with one click. Every round stays in the version history.</p>
              <a href="/user-guide.html" className={styles.textLink}>Explore document reviews<ArrowUpRight size={15} /></a>
            </div>
            <DecisionReview />
          </div>
        </section>

        <section id="delivery" className={styles.delivery} aria-labelledby="delivery-heading">
          <div className={styles.sectionInner}>
            <div className={styles.sectionCopy}>
              <h2 id="delivery-heading">Follow the requirement<br />into the code.</h2>
              <p>Trace implementation to its source. Inspect agent runs and linked pull requests, with human review guiding what ships.</p>
              <ul className={styles.simpleList}><li>Requirements linked to issues</li><li>Visible agent activity</li><li>Pull requests with their context intact</li></ul>
            </div>
            <DeliveryExample />
          </div>
        </section>

        <section className={styles.teams} aria-labelledby="teams-heading">
          <div className={styles.teamsIntro}><h2 id="teams-heading">One product.<br />A shared understanding.</h2><p>Different responsibilities.<br />The same source of context.</p></div>
          <div className={styles.teamColumns}>
            <article><h3>Product</h3><p>Keep research, requirements, and decisions connected as priorities change.</p></article>
            <article><h3>Design</h3><p>Discuss the experience where its behavior is defined. Keep feedback close to the decision.</p></article>
            <article><h3>Engineering</h3><p>Build from a clear spec. Follow the reasoning behind a task without retracing every conversation.</p></article>
          </div>
        </section>

        <section className={styles.questions} aria-labelledby="questions-heading">
          <div><h2 id="questions-heading">Before you<br />get started.</h2><a className={styles.textLink} href="/user-guide.html">Read the user guide<ArrowUpRight size={15} /></a></div>
          <div className={styles.questionList}>{questions.map(({question,answer}) => <details key={question}><summary>{question}<ChevronDown size={18} /></summary><p>{answer}</p></details>)}</div>
        </section>

        <section className={styles.closing} aria-labelledby="closing-heading"><h2 id="closing-heading">Start with a spec.<br /><span>Let your agent build from it.</span></h2><Link href={appHref} className={styles.primaryButton}>{user ? 'Open your workspace' : 'Start a workspace'}<ArrowUpRight size={18} /></Link></section>
      </main>

      <footer className={styles.footer}><Brand /><nav aria-label="Footer navigation"><a href="#knowledge">Knowledge</a><a href="#specs">Specs</a><a href="#reviews">Reviews</a><a href="/user-guide.html">Documentation<ArrowUpRight size={13} /></a></nav><span>© {new Date().getFullYear()} {APP_NAME}</span></footer>
    </div>
  );
}
