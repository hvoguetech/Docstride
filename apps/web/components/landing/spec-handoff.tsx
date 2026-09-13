"use client";

import { useEffect, useRef, useState } from "react";
import { FileText, GitPullRequest, RotateCcw } from "lucide-react";
import styles from "./spec-handoff.module.css";

function Connection({ className }: { className: string }) {
  return (
    <svg
      className={`${styles.connection} ${className}`}
      viewBox="0 0 44 100"
      preserveAspectRatio="none"
      fill="none"
      aria-hidden="true"
    >
      <path className={styles.track} d="M1 0V80Q1 99 20 99H44" />
      <path
        className={styles.progress}
        d="M1 0V80Q1 99 20 99H44"
        pathLength="1"
      />
    </svg>
  );
}

/** One short sequence follows a real requirement through review into a PR. */
export function SpecHandoff() {
  const figureRef = useRef<HTMLElement>(null);
  const [sequence, setSequence] = useState(0);
  const [motionAllowed, setMotionAllowed] = useState(false);

  useEffect(() => {
    const figure = figureRef.current;
    if (!figure) return;

    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    let played = false;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting && !preference.matches && !played) {
          played = true;
          setSequence(1);
        }
      },
      { threshold: 0.35 },
    );
    const synchronizePreference = () => {
      setMotionAllowed(!preference.matches);
      if (preference.matches) setSequence(0);
    };

    synchronizePreference();
    observer.observe(figure);
    preference.addEventListener("change", synchronizePreference);
    return () => {
      observer.disconnect();
      preference.removeEventListener("change", synchronizePreference);
    };
  }, []);

  return (
    <figure ref={figureRef} className={styles.figure}>
      <figcaption className={styles.caption}>Example workflow</figcaption>
      <ol
        key={sequence}
        className={`${styles.flow} ${sequence > 0 ? styles.playing : ""}`}
      >
        <li className={styles.requirement}>
          <FileText
            className={styles.node}
            size={23}
            strokeWidth={1.4}
            aria-hidden="true"
          />
          <div className={styles.document}>
            <div className={styles.documentHeading}>
              <span>Customer onboarding</span>
              <span className={styles.documentType}>Spec</span>
            </div>
            <p className={styles.requirementText}>
              <span className={styles.highlight}>
                Let people explore before inviting a team.
              </span>
            </p>
          </div>
          <Connection className={styles.firstConnection} />
        </li>

        <li className={styles.review}>
          <svg
            className={`${styles.node} ${styles.approvalIcon}`}
            viewBox="0 0 24 24"
            fill="none"
            aria-hidden="true"
          >
            <circle
              cx="12"
              cy="12"
              r="9"
              stroke="currentColor"
              strokeWidth="1.4"
            />
            <path
              className={styles.check}
              d="m8 12 2.7 2.7L16 9.5"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
              pathLength="1"
            />
          </svg>
          <div className={styles.reviewContent}>
            <p className={styles.reviewer}>
              Maya <span>· Product lead</span>
            </p>
            <p className={styles.decision}>
              Approved. Keep team invites optional.
            </p>
          </div>
          <Connection className={styles.secondConnection} />
        </li>

        <li className={styles.pullRequest}>
          <GitPullRequest
            className={`${styles.node} ${styles.pullRequestIcon}`}
            size={24}
            strokeWidth={1.5}
            aria-hidden="true"
          />
          <div className={styles.result}>
            <p className={styles.prLabel}>Pull request #42</p>
            <p className={styles.prTitle}>Make team invitations optional</p>
          </div>
        </li>
      </ol>
      <div className={styles.controls}>
        {motionAllowed && (
          <button
            className={styles.replay}
            type="button"
            onClick={() => setSequence((current) => current + 1)}
            aria-label="Replay the requirement, approval, and pull request flow"
          >
            <RotateCcw size={13} strokeWidth={1.5} aria-hidden="true" />
            Replay flow
          </button>
        )}
      </div>
    </figure>
  );
}
