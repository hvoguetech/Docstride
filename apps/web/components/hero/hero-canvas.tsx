'use client';

// License-free animated hero background (replaces the Remotion composition). A single
// Canvas 2D element, driven by requestAnimationFrame — zero dependencies, no license.
//
// Reproduces the same AI-first scene: drifting "aurora" orbs (radial gradients composited
// with 'lighter' for additive glow, no blur filter needed) over a deep radial base, plus
// an agent graph (nodes + edges) with data packets flowing along the edges, and a vignette.
// Motion is a seamless loop of period LOOP seconds. Respects prefers-reduced-motion by
// painting a single static frame instead of animating. DPR-aware and responsive.

import { useEffect, useRef } from 'react';

const TAU = Math.PI * 2;
const LOOP = 12; // seconds per seamless cycle

interface Orb {
  color: string;
  x: number; // center, fraction of width
  y: number; // center, fraction of height
  r: number; // radius, fraction of width
  ampx: number; // drift amplitude, fraction of width
  ampy: number; // drift amplitude, fraction of height
  k: number; // integer cycles per loop
  off: number;
}

// Two-temperature palette: warm copper = the human/spec side of the brand; cool
// indigo/teal = the agent machinery (graph below). Must stay in step with the copper
// accents hardcoded in page.tsx / hero-player.tsx.
const ORBS: Orb[] = [
  { color: '#c2571f', x: 0.24, y: 0.44, r: 0.27, ampx: 0.055, ampy: 0.096, k: 1, off: 0.0 },
  { color: '#4f46e5', x: 0.68, y: 0.36, r: 0.3, ampx: 0.064, ampy: 0.111, k: 1, off: 1.7 },
  { color: '#0e7490', x: 0.5, y: 0.8, r: 0.25, ampx: 0.047, ampy: 0.13, k: 1, off: 3.3 },
  { color: '#b8722c', x: 0.86, y: 0.2, r: 0.21, ampx: 0.041, ampy: 0.104, k: 2, off: 4.8 },
];

const NODES: [number, number][] = [
  [0.16, 0.3], [0.34, 0.64], [0.5, 0.26], [0.66, 0.58],
  [0.82, 0.34], [0.72, 0.82], [0.28, 0.84], [0.9, 0.66],
];
const EDGES: [number, number][] = [
  [0, 2], [2, 4], [0, 1], [1, 3], [3, 4], [1, 6], [3, 5], [4, 7], [2, 3],
];

function rgba(hex: string, a: number): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

export function HeroCanvas() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    let W = 0;
    let H = 0;

    const render = (tSec: number) => {
      if (W === 0 || H === 0) return;
      const phase = ((tSec % LOOP) / LOOP) * TAU;

      // Base radial background.
      ctx.globalCompositeOperation = 'source-over';
      const base = ctx.createRadialGradient(W * 0.5, H * 0.38, 0, W * 0.5, H * 0.38, Math.max(W, H) * 0.95);
      base.addColorStop(0, '#10101f');
      base.addColorStop(0.45, '#08080f');
      base.addColorStop(1, '#05050b');
      ctx.fillStyle = base;
      ctx.fillRect(0, 0, W, H);

      // Aurora orbs — additive glow.
      ctx.globalCompositeOperation = 'lighter';
      for (const o of ORBS) {
        const a = phase * o.k + o.off;
        const cx = (o.x + o.ampx * Math.sin(a)) * W;
        const cy = (o.y + o.ampy * Math.cos(a)) * H;
        const scale = 1 + 0.08 * Math.sin(phase * (o.k + 1) + o.off);
        const rad = o.r * W * scale;
        const op = 0.55 + 0.2 * Math.sin(phase * o.k + o.off * 1.4);
        const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, rad);
        g.addColorStop(0, rgba(o.color, 0.5 * op));
        g.addColorStop(0.5, rgba(o.color, 0.16 * op));
        g.addColorStop(1, rgba(o.color, 0));
        ctx.fillStyle = g;
        ctx.fillRect(0, 0, W, H);
      }
      ctx.globalCompositeOperation = 'source-over';

      // Agent graph node positions (tiny seamless drift).
      const pos = NODES.map(([nx, ny], i) => {
        const a = phase + i * 0.9;
        return { x: nx * W + Math.sin(a) * 0.006 * W, y: ny * H + Math.cos(a * 1.3) * 0.006 * H };
      });

      // Edges + flowing packets.
      for (let i = 0; i < EDGES.length; i++) {
        const [ai, bi] = EDGES[i];
        const A = pos[ai];
        const B = pos[bi];
        ctx.strokeStyle = rgba('#a5b4fc', 0.1 + 0.09 * Math.sin(phase * 2 + i));
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(A.x, A.y);
        ctx.lineTo(B.x, B.y);
        ctx.stroke();

        const p = ((tSec * 2) / LOOP + i * 0.37) % 1;
        const px = A.x + (B.x - A.x) * p;
        const py = A.y + (B.y - A.y) * p;
        // Packets are warm copper — work flowing through the cool machine.
        ctx.fillStyle = rgba('#f4a97a', Math.sin(p * Math.PI) * 0.9);
        ctx.beginPath();
        ctx.arc(px, py, 3, 0, TAU);
        ctx.fill();
      }

      // Nodes (glow + core).
      for (let i = 0; i < pos.length; i++) {
        const n = pos[i];
        const pulse = 0.6 + 0.4 * Math.sin(phase * 2 + i * 0.8);
        const glow = ctx.createRadialGradient(n.x, n.y, 0, n.x, n.y, 18);
        glow.addColorStop(0, rgba('#818cf8', 0.28 * pulse));
        glow.addColorStop(1, rgba('#818cf8', 0));
        ctx.fillStyle = glow;
        ctx.beginPath();
        ctx.arc(n.x, n.y, 18, 0, TAU);
        ctx.fill();
        ctx.fillStyle = rgba('#f3ece0', 0.85);
        ctx.beginPath();
        ctx.arc(n.x, n.y, 4.5, 0, TAU);
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.beginPath();
        ctx.arc(n.x, n.y, 2, 0, TAU);
        ctx.fill();
      }

      // Vignette.
      const vig = ctx.createRadialGradient(W * 0.5, H * 0.5, Math.min(W, H) * 0.3, W * 0.5, H * 0.5, Math.max(W, H) * 0.75);
      vig.addColorStop(0, 'rgba(0,0,0,0)');
      vig.addColorStop(1, 'rgba(0,0,0,0.55)');
      ctx.fillStyle = vig;
      ctx.fillRect(0, 0, W, H);
    };

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      W = rect.width;
      H = rect.height;
      canvas.width = Math.max(1, Math.floor(W * dpr));
      canvas.height = Math.max(1, Math.floor(H * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (reduced) render(4); // repaint the static frame at the new size
    };

    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);

    if (reduced) {
      return () => ro.disconnect();
    }

    let raf = 0;
    let start = 0;
    const loop = (ts: number) => {
      if (!start) start = ts;
      render((ts - start) / 1000);
      raf = window.requestAnimationFrame(loop);
    };
    raf = window.requestAnimationFrame(loop);

    return () => {
      window.cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, []);

  return <canvas ref={ref} className="block h-full w-full" style={{ background: '#05050b' }} />;
}

export default HeroCanvas;
