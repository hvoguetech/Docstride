'use client';

import { useId, useRef, useState, type KeyboardEvent } from 'react';
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronRight,
  ChevronsUpDown,
  FileText,
  GitPullRequest,
  History,
  Home,
  Inbox,
  LayoutGrid,
  MessageSquare,
  PanelLeftClose,
  RotateCcw,
  ScrollText,
} from 'lucide-react';
import styles from './product-walkthrough.module.css';
import { APP_NAME, DocstrideGlyph } from '@/components/brand/docstride-logo';

const views = [
  { id: 'spec', label: 'Document', Icon: FileText },
  { id: 'history', label: 'Version history', Icon: History },
  { id: 'work', label: 'Linked work', Icon: GitPullRequest },
] as const;

type View = (typeof views)[number]['id'];

const versions = [
  {
    number: 3,
    title: 'Make invitations optional',
    author: 'Jamie Lee',
    base: 1,
    addition: 'Invite your team, or explore on your own.',
  },
  {
    number: 2,
    title: 'Define the welcome flow',
    author: 'Alex Chen',
    base: 1,
    addition: 'Invite your team in the welcome flow.',
  },
  {
    number: 1,
    title: 'First published spec',
    author: 'Alex Chen',
    base: 0,
    addition: 'Create a workspace and invite your team.',
  },
] as const;

const linkedWork = [
  {
    id: 'CP-24',
    name: 'Create the workspace setup flow',
    state: 'In review',
    detail: 'FR-1 · Workspace creation',
    source: 'Pull request #42',
  },
  {
    id: 'CP-25',
    name: 'Make teammate invitations optional',
    state: 'In progress',
    detail: 'FR-2 · Team invitations',
    source: 'Agent run #18',
  },
  {
    id: 'CP-26',
    name: 'Add a first-product checklist',
    state: 'Planned',
    detail: 'FR-3 · First useful moment',
    source: 'Ready to pick up',
  },
] as const;

export function ProductWalkthrough() {
  const tourId = useId();
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const [view, setView] = useState<View>('spec');
  const [version, setVersion] = useState(3);
  const [resolved, setResolved] = useState(false);
  const [announcement, setAnnouncement] = useState('');
  const selectedVersion =
    versions.find((item) => item.number === version) ?? versions[0];

  function handleTabKeyDown(
    event: KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) {
    let nextIndex: number;
    if (event.key === 'ArrowRight') nextIndex = (index + 1) % views.length;
    else if (event.key === 'ArrowLeft')
      nextIndex = (index - 1 + views.length) % views.length;
    else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = views.length - 1;
    else return;

    event.preventDefault();
    setView(views[nextIndex].id);
    tabRefs.current[nextIndex]?.focus();
  }

  function toggleResolved() {
    setResolved(!resolved);
    setAnnouncement(
      resolved
        ? 'Discussion reopened. One open thread.'
        : 'Thread resolved. The discussion stays with the spec.',
    );
  }

  return (
    <div className={styles.demo}>
      <div className={styles.demoTop}>
        <span className={styles.windowDots} aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
        <span className={styles.windowTitle}>
          Acme workspace <span>/</span> Customer portal
        </span>
        <span className={styles.demoLabel}>
          <span /> Interactive preview
        </span>
      </div>

      <div className={styles.demoLayout}>
        <aside
          className={styles.demoSidebar}
          aria-label="Example workspace navigation"
        >
          <div className={styles.demoBrand}>
            <span><DocstrideGlyph size={21} /></span>
            <strong>{APP_NAME}</strong>
            <PanelLeftClose size={16} aria-hidden="true" />
          </div>
          <div className={styles.workspaceNav}>
            <div className={styles.sidebarItem}>
              <Home size={16} />
              Dashboard
            </div>
            <div className={styles.sidebarItem}>
              <Inbox size={16} />
              Inbox <span className={styles.inboxCount}>2</span>
            </div>
            <div className={styles.sidebarItem}>
              <FileText size={16} />
              Documents
            </div>
          </div>
          <div className={styles.productScope}>
            <div className={styles.demoProduct}>
              <span>CP</span>
              <div>
                Customer portal<small>Product</small>
              </div>
              <ChevronsUpDown size={12} aria-hidden="true" />
            </div>
            <div className={styles.sidebarItem}>
              <LayoutGrid size={16} />
              Overview
            </div>
            <button
              type="button"
              className={styles.sidebarActive}
              onClick={() => setView('spec')}
            >
              <ScrollText size={16} />
              Specs <span>3</span>
            </button>
            <div className={styles.sidebarItem}>
              <BookOpen size={16} />
              Knowledge
            </div>
            <div className={styles.sidebarItem}>
              <History size={16} />
              Activity
            </div>
            <div className={styles.selectedDoc}>
              <span />
              Customer onboarding
            </div>
          </div>
          <div className={styles.sidebarAccount}>
            <span className={styles.accountAvatar}>JL</span>
            <div>
              Jamie Lee<small>Acme workspace</small>
            </div>
            <ChevronsUpDown size={12} aria-hidden="true" />
          </div>
        </aside>

        <div className={styles.demoMain}>
          <div className={styles.demoBreadcrumb}>
            <span>
              <ScrollText size={15} aria-hidden="true" />
              <span className={styles.breadcrumbParent}>Specs</span>
              <ChevronRight size={13} aria-hidden="true" />
              <strong>Customer onboarding</strong>
            </span>
            <span className={styles.published}>
              <CheckCircle2 size={12} />
              v3 · Published
            </span>
          </div>
          <div
            className={styles.demoTabs}
            role="tablist"
            aria-label="Product tour views"
          >
            {views.map(({ id, label, Icon }, index) => (
              <button
                type="button"
                id={`${tourId}-tab-${id}`}
                key={id}
                ref={(element) => {
                  tabRefs.current[index] = element;
                }}
                role="tab"
                aria-selected={view === id}
                aria-controls={`${tourId}-panel-${id}`}
                tabIndex={view === id ? 0 : -1}
                onClick={() => setView(id)}
                onKeyDown={(event) => handleTabKeyDown(event, index)}
                className={view === id ? styles.activeTab : undefined}
              >
                <Icon size={14} aria-hidden="true" />
                {label}
                {id === 'work' && <span>3</span>}
              </button>
            ))}
          </div>

          <div
            className={styles.demoContent}
            role="tabpanel"
            hidden={view !== 'spec'}
            id={`${tourId}-panel-spec`}
            aria-labelledby={`${tourId}-tab-spec`}
            tabIndex={0}
          >
            <div className={styles.specLayout}>
              <article className={styles.specPaper}>
                <div className={styles.specMeta}>
                  <span>
                    <FileText size={12} /> PRODUCT SPEC
                  </span>
                  <span>Updated just now</span>
                </div>
                <h3>
                  Make the first five
                  <br />
                  minutes count.
                </h3>
                <p>
                  Help new customers reach their first useful moment without a
                  call, a manual, or a support ticket.
                </p>
                <div className={styles.documentOwner}>
                  <span>AC</span>Alex Chen{' '}
                  <span className={styles.ownerDivider}>·</span> Product lead
                </div>
                <h4>What success looks like</h4>
                <div className={styles.criteria}>
                  <span>
                    <Check size={15} />
                    Create a workspace in under a minute
                  </span>
                  <span>
                    <Check size={15} />
                    Invite teammates in the same flow
                  </span>
                  <span>
                    <Check size={15} />
                    Start with a clear next step
                  </span>
                </div>
                <h4>The onboarding flow</h4>
                <div className={styles.flow}>
                  <span>Sign up</span>
                  <ArrowRight size={13} aria-hidden="true" />
                  <span>Workspace</span>
                  <ArrowRight size={13} aria-hidden="true" />
                  <span className={styles.flowFinish}>
                    First product <Check size={12} />
                  </span>
                </div>
                <div className={styles.specNote}>
                  <span className={styles.noteIcon}>
                    <MessageSquare size={15} />
                  </span>
                  <div>
                    <strong>A decision, with context.</strong>
                    <p>
                      Let people explore before inviting a team. The first
                      experience should work for one person, too.
                    </p>
                  </div>
                </div>
              </article>

              <aside
                className={styles.demoComments}
                aria-label="Example spec discussion"
              >
                <div className={styles.discussionHeading}>
                  <MessageSquare size={15} />
                  Discussion <span>{resolved ? 0 : 1}</span>
                </div>
                <div className={styles.comment} data-resolved={resolved}>
                  <div className={styles.commentAuthor}>
                    <span className={styles.avatar}>JL</span>
                    <strong>
                      Jamie Lee<small>Product designer · just now</small>
                    </strong>
                  </div>
                  <blockquote>“Invite teammates in the same flow”</blockquote>
                  <p>
                    Can we make this optional? Solo users should get straight to
                    their product.
                  </p>
                  <button
                    type="button"
                    onClick={toggleResolved}
                    aria-pressed={resolved}
                  >
                    {resolved ? <RotateCcw size={13} /> : <Check size={13} />}
                    {resolved ? 'Resolved · Reopen' : 'Resolve thread'}
                  </button>
                </div>
                <div className={styles.commentHint}>
                  <span>
                    <CheckCircle2 size={15} />
                  </span>
                  <p>
                    {resolved
                      ? 'Decision made. Context kept.'
                      : 'Good decisions start with a conversation.'}
                    <small>
                      {resolved
                        ? 'The discussion is still here whenever you need it.'
                        : 'Feedback lives right beside the work it shapes.'}
                    </small>
                  </p>
                </div>
              </aside>
            </div>
          </div>

          <div
            className={styles.demoContent}
            role="tabpanel"
            hidden={view !== 'history'}
            id={`${tourId}-panel-history`}
            aria-labelledby={`${tourId}-tab-history`}
            tabIndex={0}
          >
            <div className={styles.historyDemo}>
              <span className={styles.sectionMeta}>
                <History size={13} /> EVERY VERSION HAS A STARTING POINT
              </span>
              <h3>
                See what changed.
                <br />
                And where it started.
              </h3>
              <p className={styles.viewDescription}>
                A clear history of the decisions that move your product forward.
              </p>
              <div className={styles.historyGrid}>
                <div
                  className={styles.versionList}
                  aria-label="Published versions"
                >
                  {versions.map((item) => (
                    <button
                      type="button"
                      key={item.number}
                      onClick={() => {
                        setVersion(item.number);
                        setAnnouncement(
                          `Showing version ${item.number}, compared with version ${item.base}.`,
                        );
                      }}
                      aria-pressed={version === item.number}
                      className={
                        version === item.number
                          ? styles.selectedVersion
                          : undefined
                      }
                    >
                      <span>v{item.number}</span>
                      <div>
                        {item.title}
                        <small>
                          Based on v{item.base} · {item.author}
                        </small>
                      </div>
                      {item.number === 3 && (
                        <CheckCircle2 size={15} aria-label="Latest version" />
                      )}
                    </button>
                  ))}
                </div>
                <div className={styles.demoDiff} key={version}>
                  <div className={styles.diffHeader}>
                    <span>
                      v{version} <ArrowUpRight size={13} /> compared with v
                      {selectedVersion.base}
                    </span>
                    <span>1 change</span>
                  </div>
                  <span className={styles.diffFile}>
                    <FileText size={13} />
                    customer-onboarding.md
                  </span>
                  <p className={styles.diffRemoved}>
                    <span aria-label="Removed">−</span>Invite your team to
                    continue.
                  </p>
                  <p className={styles.diffAdded}>
                    <span aria-label="Added">+</span>
                    {selectedVersion.addition}
                  </p>
                  <p className={styles.diffNote}>
                    <History size={14} />
                    Published snapshots stay intact. Start from an earlier
                    version and publish a new one.
                  </p>
                </div>
              </div>
              <div className={styles.viewFootnote}>
                <CheckCircle2 size={14} />
                The original, the changes, and the reasoning. All in one place.
              </div>
            </div>
          </div>

          <div
            className={styles.demoContent}
            role="tabpanel"
            hidden={view !== 'work'}
            id={`${tourId}-panel-work`}
            aria-labelledby={`${tourId}-tab-work`}
            tabIndex={0}
          >
            <div className={styles.workDemo}>
              <span className={styles.sectionMeta}>
                <GitPullRequest size={13} /> FROM THE SPEC TO THE IMPLEMENTATION
              </span>
              <h3>
                The work, connected
                <br />
                to the reason behind it.
              </h3>
              <p className={styles.viewDescription}>
                Every requirement has a next step. Every task has a clear
                source.
              </p>
              <div className={styles.workSummary}>
                <span>
                  <span />3 linked tasks
                </span>
                <span>
                  Customer onboarding <ArrowUpRight size={13} />
                </span>
              </div>
              <div className={styles.workList}>
                {linkedWork.map((item, index) => (
                  <div className={styles.workRow} key={item.id}>
                    <span className={styles.workIcon}>
                      <GitPullRequest size={16} />
                    </span>
                    <div className={styles.workDetails}>
                      <span className={styles.workId}>{item.id}</span>
                      <strong>{item.name}</strong>
                      <small>
                        {item.detail}
                        <span> · {item.source}</span>
                      </small>
                    </div>
                    <span className={styles.workState} data-stage={index}>
                      <span />
                      {item.state}
                    </span>
                  </div>
                ))}
              </div>
              <div className={styles.viewFootnote}>
                <ScrollText size={14} />
                Follow any task back to the requirement that started it.
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className={styles.demoBottom}>
        <span>
          <span />
          Example workspace
        </span>
        <span>
          Try the tabs. Explore the details.
          <ArrowUpRight size={12} aria-hidden="true" />
        </span>
      </div>
      <span className={styles.srOnly} aria-live="polite" role="status">
        {announcement}
      </span>
    </div>
  );
}
