'use client';

// Remotion hero background composition (AI-first aesthetic). Rendered live in the
// browser via @remotion/player (see hero-player.tsx) — NOT the Remotion CLI, so no
// Root/registerRoot is needed.
//
// Everything is a seamless loop: each animated quantity is a function of
// t = frame / durationInFrames (0→1) multiplied by an INTEGER number of cycles, so
// the last frame lines up with the first and the Player's `loop` has no visible seam.
//
// Layers (back → front): deep radial base · drifting blurred "aurora" orbs (screen
// blend for additive glow) · an agent graph (nodes + edges) with data packets flowing
// along the edges · a vignette for depth. Headline text is NOT drawn here — it's
// crisp, selectable DOM overlaid by hero-player.tsx.

import React from 'react';
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from 'remotion';

const TAU = Math.PI * 2;

interface Orb {
  color: string;
  x: number; // center, fraction of width
  y: number; // center, fraction of height
  size: number; // px on the composition canvas
  ampx: number;
  ampy: number;
  k: number; // integer cycles per loop (keeps the drift seamless)
  off: number; // phase offset
}

const ORBS: Orb[] = [
  { color: '#7c3aed', x: 0.24, y: 0.44, size: 560, ampx: 70, ampy: 52, k: 1, off: 0.0 },
  { color: '#2563eb', x: 0.68, y: 0.36, size: 620, ampx: 82, ampy: 60, k: 1, off: 1.7 },
  { color: '#06b6d4', x: 0.5, y: 0.8, size: 520, ampx: 60, ampy: 70, k: 1, off: 3.3 },
  { color: '#d946ef', x: 0.86, y: 0.2, size: 430, ampx: 52, ampy: 56, k: 2, off: 4.8 },
];

// Agent graph — node positions as fractions of the canvas.
const NODES: [number, number][] = [
  [0.16, 0.3],
  [0.34, 0.64],
  [0.5, 0.26],
  [0.66, 0.58],
  [0.82, 0.34],
  [0.72, 0.82],
  [0.28, 0.84],
  [0.9, 0.66],
];
const EDGES: [number, number][] = [
  [0, 2],
  [2, 4],
  [0, 1],
  [1, 3],
  [3, 4],
  [1, 6],
  [3, 5],
  [4, 7],
  [2, 3],
];

export const HeroComposition: React.FC = () => {
  const frame = useCurrentFrame();
  const { durationInFrames, width: W, height: H } = useVideoConfig();
  const t = durationInFrames > 0 ? frame / durationInFrames : 0; // 0→1, loops

  // Resolve node pixel positions with a tiny seamless drift.
  const nodePos = NODES.map(([nx, ny], i) => {
    const a = t * TAU + i * 0.9;
    return {
      x: nx * W + Math.sin(a) * 8,
      y: ny * H + Math.cos(a * 1.3) * 8,
    };
  });

  return (
    <AbsoluteFill
      style={{
        backgroundColor: '#05050b',
        backgroundImage:
          'radial-gradient(120% 120% at 50% 38%, #10101f 0%, #08080f 45%, #050509 100%)',
        overflow: 'hidden',
      }}
    >
      {/* Aurora orbs */}
      {ORBS.map((o, i) => {
        const a = t * TAU * o.k + o.off;
        const x = o.x * W + Math.sin(a) * o.ampx;
        const y = o.y * H + Math.cos(a) * o.ampy;
        const scale = 1 + 0.08 * Math.sin(t * TAU * (o.k + 1) + o.off);
        const opacity = 0.55 + 0.2 * Math.sin(t * TAU * o.k + o.off * 1.4);
        return (
          <div
            key={i}
            style={{
              position: 'absolute',
              left: x - o.size / 2,
              top: y - o.size / 2,
              width: o.size,
              height: o.size,
              borderRadius: '50%',
              background: `radial-gradient(circle at 50% 50%, ${o.color} 0%, ${o.color}00 70%)`,
              filter: 'blur(64px)',
              mixBlendMode: 'screen',
              transform: `scale(${scale})`,
              opacity,
            }}
          />
        );
      })}

      {/* Agent graph: edges, flowing data packets, nodes */}
      <svg
        width={W}
        height={H}
        viewBox={`0 0 ${W} ${H}`}
        style={{ position: 'absolute', inset: 0 }}
      >
        {EDGES.map(([ai, bi], i) => {
          const a = nodePos[ai];
          const b = nodePos[bi];
          const lineOpacity = 0.1 + 0.09 * Math.sin(t * TAU * 2 + i);
          // Packet travels A→B once per loop, offset per edge; fades at both ends so
          // its wrap-around (B→A) is invisible.
          const p = (t * 2 + i * 0.37) % 1;
          const px = a.x + (b.x - a.x) * p;
          const py = a.y + (b.y - a.y) * p;
          const packetOpacity = Math.sin(p * Math.PI) * 0.9;
          return (
            <g key={i}>
              <line
                x1={a.x}
                y1={a.y}
                x2={b.x}
                y2={b.y}
                stroke="#a5b4fc"
                strokeWidth={1}
                strokeOpacity={lineOpacity}
              />
              <circle cx={px} cy={py} r={3} fill="#c7d2fe" opacity={packetOpacity} />
            </g>
          );
        })}
        {nodePos.map((n, i) => {
          const pulse = 0.6 + 0.4 * Math.sin(t * TAU * 2 + i * 0.8);
          return (
            <g key={i}>
              <circle cx={n.x} cy={n.y} r={16} fill="#818cf8" opacity={0.12 * pulse} />
              <circle cx={n.x} cy={n.y} r={5} fill="#e0e7ff" opacity={0.85} />
              <circle cx={n.x} cy={n.y} r={2} fill="#ffffff" />
            </g>
          );
        })}
      </svg>

      {/* Vignette for depth */}
      <AbsoluteFill
        style={{
          background:
            'radial-gradient(100% 100% at 50% 50%, rgba(0,0,0,0) 55%, rgba(0,0,0,0.55) 100%)',
        }}
      />
    </AbsoluteFill>
  );
};

export default HeroComposition;
