'use client';

// Hero banner: a license-free animated Canvas background (hero-canvas.tsx) with a crisp,
// accessible DOM headline/CTAs overlaid. The area is aspect-locked so there's no layout
// shift, and the headline animates in once on mount (the looping motion lives in the
// canvas). prefers-reduced-motion is honored by both layers (the canvas paints a still
// frame; the text skips its entrance transform).
//
// Typography relies on the --font-display / --font-mono-spec CSS variables set by the
// landing page wrapper (Instrument Serif / IBM Plex Mono). Colors are explicit copper —
// the landing page is theme-independent by design.

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowRight, Sparkles } from 'lucide-react';
import { HeroCanvas } from './hero-canvas';

export function HeroPlayer() {
  const [reduced, setReduced] = useState(false);
  const [shown, setShown] = useState(false);

  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    setReduced(mq.matches);
    const onChange = () => setReduced(mq.matches);
    mq.addEventListener('change', onChange);
    const id = window.requestAnimationFrame(() => setShown(true));
    return () => {
      mq.removeEventListener('change', onChange);
      window.cancelAnimationFrame(id);
    };
  }, []);

  const enter = (delay: number): React.CSSProperties =>
    reduced
      ? {}
      : {
          transition: 'opacity 700ms ease-out, transform 700ms ease-out',
          transitionDelay: `${delay}ms`,
          opacity: shown ? 1 : 0,
          transform: shown ? 'translateY(0)' : 'translateY(12px)',
        };

  return (
    <section className="relative overflow-hidden rounded-2xl border border-white/10 bg-[#050508] shadow-xl">
      {/* Animated canvas background (aspect-locked → no CLS) */}
      <div className="aspect-[1280/540] w-full">
        <HeroCanvas />
      </div>

      {/* Left-weighted scrim so the headline stays legible over the motion */}
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-r from-black/75 via-black/35 to-transparent" />

      {/* Headline / CTAs (real DOM, overlaid) */}
      <div className="absolute inset-0 flex flex-col justify-center gap-4 px-6 sm:px-10 lg:px-14">
        <div style={enter(0)}>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#e8946a]/25 bg-[#c2571f]/10 px-3 py-1 text-[11px] font-medium uppercase tracking-[0.18em] text-[#e8946a] backdrop-blur-sm [font-family:var(--font-mono-spec)]">
            <Sparkles className="h-3.5 w-3.5" />
            Agent-native · spec-driven
          </span>
        </div>
        <h1
          style={enter(90)}
          className="max-w-2xl text-4xl font-normal leading-[1.05] tracking-tight text-[#f4efe6] [font-family:var(--font-display)] sm:text-5xl lg:text-6xl"
        >
          Where specs become{' '}
          <em className="bg-gradient-to-br from-[#f0b28a] to-[#d97a4a] bg-clip-text italic text-transparent">
            software
          </em>
          .
        </h1>
        <p style={enter(180)} className="max-w-xl text-sm text-white/70 sm:text-base">
          Agents plan, build, and ship against your specs — every run traced, every
          decision accountable to a human.
        </p>
        <div style={enter(270)} className="flex flex-wrap items-center gap-3 pt-1">
          <Link
            href="/register"
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#cf6d3d] px-5 py-2.5 text-sm font-semibold text-[#190c05] shadow-sm transition-colors hover:bg-[#e07f4e]"
          >
            Start free
            <ArrowRight className="h-4 w-4" />
          </Link>
          <Link
            href="/login"
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 bg-white/5 px-5 py-2.5 text-sm font-semibold text-white backdrop-blur-sm transition-colors hover:bg-white/10"
          >
            Sign in
          </Link>
        </div>
      </div>
    </section>
  );
}

export default HeroPlayer;
