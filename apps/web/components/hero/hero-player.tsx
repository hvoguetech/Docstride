'use client';

// Live hero banner backed by a Remotion composition (hero-composition.tsx) played in
// the browser via @remotion/player. The Player is dynamically imported with ssr:false
// (it touches window/canvas), and the area is aspect-locked so there's no layout shift
// while it loads. The headline/CTAs are real DOM overlaid on top — selectable,
// accessible, and animated in once on mount (the looping motion lives in the canvas).

import { useEffect, useState } from 'react';
import dynamic from 'next/dynamic';
import Link from 'next/link';
import { ArrowRight, Sparkles } from 'lucide-react';
import { HeroComposition } from './hero-composition';

// Cast away the generic PlayerProps<T> — we pass a props-less composition, and the
// dynamic() wrapper otherwise loses the exact prop types.
const Player = dynamic(
  () => import('@remotion/player').then((m) => m.Player),
  {
    ssr: false,
    loading: () => <div className="h-full w-full bg-[#05050b]" />,
  },
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
) as unknown as React.ComponentType<any>;

const FPS = 30;
const DURATION = 360; // 12s seamless loop

export function HeroPlayer() {
  const [reduced, setReduced] = useState(false);
  const [shown, setShown] = useState(false);

  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    setReduced(mq.matches);
    const onChange = () => setReduced(mq.matches);
    mq.addEventListener('change', onChange);
    // Trigger the one-time text entrance after mount.
    const id = window.requestAnimationFrame(() => setShown(true));
    return () => {
      mq.removeEventListener('change', onChange);
      window.cancelAnimationFrame(id);
    };
  }, []);

  // Staggered entrance: fade + rise, unless the user prefers reduced motion.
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
    <section className="relative overflow-hidden rounded-2xl border border-white/10 bg-[#05050b] shadow-xl">
      {/* Animated Remotion background (aspect-locked → no CLS) */}
      <div className="aspect-[1280/540] w-full">
        <Player
          component={HeroComposition}
          durationInFrames={DURATION}
          fps={FPS}
          compositionWidth={1280}
          compositionHeight={540}
          style={{ width: '100%', height: '100%' }}
          inputProps={{}}
          autoPlay={!reduced}
          loop
          controls={false}
          clickToPlay={false}
          doubleClickToFullscreen={false}
          initialFrame={reduced ? 90 : 0}
        />
      </div>

      {/* Left-weighted scrim so the headline stays legible over the motion */}
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-r from-black/75 via-black/35 to-transparent" />

      {/* Headline / CTAs (real DOM, overlaid) */}
      <div className="absolute inset-0 flex flex-col justify-center gap-4 px-6 sm:px-10 lg:px-14">
        <div style={enter(0)}>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/5 px-3 py-1 text-xs font-medium text-indigo-100 backdrop-blur-sm">
            <Sparkles className="h-3.5 w-3.5" />
            Agent-native · spec-driven
          </span>
        </div>
        <h1
          style={enter(90)}
          className="max-w-2xl bg-gradient-to-br from-white to-indigo-200 bg-clip-text text-3xl font-bold leading-tight tracking-tight text-transparent sm:text-4xl lg:text-5xl"
        >
          Where specs become software.
        </h1>
        <p style={enter(180)} className="max-w-xl text-sm text-white/70 sm:text-base">
          Agents plan, build, and ship against your specs — every run traced, every
          decision accountable to a human.
        </p>
        <div style={enter(270)} className="flex flex-wrap items-center gap-3 pt-1">
          <Link
            href="/repositories"
            className="inline-flex items-center gap-1.5 rounded-lg bg-white px-4 py-2 text-sm font-semibold text-slate-900 shadow-sm transition-colors hover:bg-indigo-50"
          >
            Browse projects
            <ArrowRight className="h-4 w-4" />
          </Link>
          <Link
            href="/fleet"
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 bg-white/5 px-4 py-2 text-sm font-semibold text-white backdrop-blur-sm transition-colors hover:bg-white/10"
          >
            Agent fleet
          </Link>
        </div>
      </div>
    </section>
  );
}

export default HeroPlayer;
