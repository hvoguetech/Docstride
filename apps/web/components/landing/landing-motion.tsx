'use client';

import { useEffect, useRef, type ReactNode } from 'react';

/** Content remains visible without JavaScript, and respects motion preferences. */
export function LandingMotion({
  children,
  className,
}: {
  children: ReactNode;
  className: string;
}) {
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
    if (!root.current || !('IntersectionObserver' in window)) return;
    const elements = Array.from(
      root.current.querySelectorAll<HTMLElement>('[data-reveal]'),
    );
    const animations = new Set<Animation>();
    let observer: IntersectionObserver | undefined;

    const stop = () => {
      observer?.disconnect();
      elements.forEach((element) => {
        element.style.removeProperty('opacity');
      });
      animations.forEach((animation) => animation.cancel());
      animations.clear();
    };

    const start = () => {
      stop();
      if (preference.matches) return;
      observer = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            const element = entry.target as HTMLElement;
            element.style.removeProperty('opacity');
            if (typeof element.animate === 'function') {
              const animation = element.animate(
                [
                  { opacity: 0, transform: 'translateY(20px)' },
                  { opacity: 1, transform: 'translateY(0)' },
                ],
                {
                  duration: 560,
                  delay: Number(element.dataset.revealDelay || 0),
                  easing: 'cubic-bezier(.2,.7,.2,1)',
                  fill: 'backwards',
                },
              );
              animations.add(animation);
              animation.onfinish = () => {
                animations.delete(animation);
              };
            }
            observer?.unobserve(element);
          });
        },
        { threshold: 0.08 },
      );
      elements.forEach((element) => {
        if (
          element.getBoundingClientRect().top >= window.innerHeight &&
          typeof element.animate === 'function'
        ) {
          element.style.opacity = '0';
          observer?.observe(element);
        }
      });
    };

    // Keyboard navigation must never land in visually hidden content.
    const revealFocused = (event: FocusEvent) => {
      if (!(event.target instanceof HTMLElement)) return;
      const element = event.target.closest<HTMLElement>('[data-reveal]');
      if (element) {
        element.style.removeProperty('opacity');
        observer?.unobserve(element);
      }
    };
    const current = root.current;
    start();
    preference.addEventListener('change', start);
    current.addEventListener('focusin', revealFocused);
    return () => {
      stop();
      preference.removeEventListener('change', start);
      current.removeEventListener('focusin', revealFocused);
    };
  }, []);

  return (
    <div ref={root} className={className}>
      {children}
    </div>
  );
}
