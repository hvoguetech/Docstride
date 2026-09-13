"use client";

import { useId, useRef, useState, type KeyboardEvent } from "react";
import styles from "./decision-review.module.css";

const versions = ["original", "revised"] as const;
type Version = (typeof versions)[number];

/** A small, interactive excerpt showing how a review changes a requirement. */
export function DecisionReview() {
  const [version, setVersion] = useState<Version>("original");
  const id = useId();
  const tabs = useRef<Array<HTMLButtonElement | null>>([]);

  function changeVersion(
    event: KeyboardEvent<HTMLButtonElement>,
    index: number,
  ) {
    let nextIndex: number;

    switch (event.key) {
      case "ArrowRight":
        nextIndex = (index + 1) % versions.length;
        break;
      case "ArrowLeft":
        nextIndex = (index - 1 + versions.length) % versions.length;
        break;
      case "Home":
        nextIndex = 0;
        break;
      case "End":
        nextIndex = versions.length - 1;
        break;
      default:
        return;
    }

    event.preventDefault();
    setVersion(versions[nextIndex]);
    tabs.current[nextIndex]?.focus();
  }

  return (
    <div className={styles.review}>
      <p className={styles.caption}>Customer onboarding · Example review</p>

      <div
        className={styles.tabs}
        role="tablist"
        aria-label="Requirement version"
      >
        {versions.map((item, index) => (
          <button
            key={item}
            ref={(element) => {
              tabs.current[index] = element;
            }}
            className={styles.tab}
            type="button"
            role="tab"
            id={`${id}-${item}-tab`}
            aria-controls={`${id}-${item}-panel`}
            aria-selected={version === item}
            tabIndex={version === item ? 0 : -1}
            onClick={() => setVersion(item)}
            onKeyDown={(event) => changeVersion(event, index)}
          >
            {item === "original" ? "Original" : "Revised"}
          </button>
        ))}
      </div>

      <div className={styles.requirement}>
        <div
          id={`${id}-original-panel`}
          role="tabpanel"
          aria-labelledby={`${id}-original-tab`}
          className={styles.panel}
          hidden={version !== "original"}
          tabIndex={0}
        >
          <p className={styles.excerpt}>Invite your team to continue.</p>
        </div>
        <div
          id={`${id}-revised-panel`}
          role="tabpanel"
          aria-labelledby={`${id}-revised-tab`}
          className={styles.panel}
          hidden={version !== "revised"}
          tabIndex={0}
        >
          <p
            className={`${styles.excerpt} ${version === "revised" ? styles.revisedExcerpt : ""}`}
          >
            Invite your team,{" "}
            <span className={styles.changed}>or explore on your own.</span>
          </p>
        </div>
      </div>

      <div className={styles.feedback}>
        <p className={styles.reviewer}>Product review</p>
        <blockquote>
          Can we make this optional for someone trying the product alone?
        </blockquote>
      </div>
    </div>
  );
}
