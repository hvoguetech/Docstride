import { ArrowDown, BookOpen, Check, FileText, GitPullRequest, MessageSquare, Terminal } from 'lucide-react';
import styles from './product-examples.module.css';

export function KnowledgeExample() {
  return (
    <figure className={styles.knowledge} aria-label="Example product knowledge informing an onboarding spec">
      <figcaption><BookOpen size={18} /><span>Customer portal<span className={styles.scope}> / Knowledge</span></span></figcaption>
      <ul className={styles.sources}>
        <li><span className={styles.sourceDot} /><div><strong>Customer interviews</strong><p>New users want to explore on their own.</p></div></li>
        <li><span className={styles.sourceDot} /><div><strong>Product decisions</strong><p>Let people try the product before inviting a team.</p></div></li>
        <li><span className={styles.sourceDot} /><div><strong>Technical context</strong><p>Invitations can be sent after setup.</p></div></li>
      </ul>
      <div className={styles.knowledgeResult}><ArrowDown size={17} /><span>Context for <strong>Customer onboarding</strong></span></div>
    </figure>
  );
}

export function SpecExample() {
  return (
    <figure className={styles.document} aria-label="Example onboarding spec with acceptance criteria">
      <figcaption><FileText size={16} />Customer onboarding<span>Spec excerpt</span></figcaption>
      <h3>A useful first<br />five minutes.</h3>
      <p>Let new customers explore before inviting teammates.</p>
      <h4>Acceptance criteria</h4>
      <ul><li><Check size={16} />A solo user can continue.</li><li><Check size={16} />An invitation can be sent later.</li><li><Check size={16} />The next step is clear.</li></ul>
      <div className={styles.documentFeedback}><MessageSquare size={16} /><span>Feedback stays with the requirement.</span></div>
    </figure>
  );
}

const work = [
  { icon: FileText, reference: 'FR-2', title: 'Optional team invitations', kind: 'Approved requirement' },
  { icon: FileText, reference: '#25', title: 'Update the invitation step', kind: 'Linked issue' },
  { icon: Terminal, reference: 'Run 18', title: 'Implementation ready', kind: 'Agent run' },
  { icon: GitPullRequest, reference: '#42', title: 'Make team invitations optional', kind: 'Pull request · In review' },
];

export function DeliveryExample() {
  return (
    <figure className={styles.delivery} aria-label="Example requirement linked to an issue, agent run, and pull request">
      <figcaption>One requirement, through every step.</figcaption>
      <ol className={styles.linkedWork}>{work.map(({icon: Icon,reference,title,kind}) => <li key={reference}><span className={styles.workIcon}><Icon size={19} /></span><div><span className={styles.workKind}>{kind}</span><h3>{title}</h3></div><span className={styles.reference}>{reference}</span></li>)}</ol>
    </figure>
  );
}
