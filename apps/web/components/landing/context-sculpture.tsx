'use client';

import { useEffect, useRef, useState } from 'react';
import styles from './context-sculpture.module.css';

type Vector = { x: number; y: number; z: number };
type Section = { left: Vector; right: Vector; normal: Vector };
type Projection = Vector & { scale: number };

const TAU = Math.PI * 2;
const SECTION_COUNT = 224;
const STRAND_COUNT = 42;

function normalize(point: Vector): Vector {
  const length = Math.hypot(point.x, point.y, point.z) || 1;
  return { x: point.x / length, y: point.y / length, z: point.z / length };
}

function subtract(a: Vector, b: Vector): Vector {
  return { x: a.x - b.x, y: a.y - b.y, z: a.z - b.z };
}

function cross(a: Vector, b: Vector): Vector {
  return {
    x: a.y * b.z - a.z * b.y,
    y: a.z * b.x - a.x * b.z,
    z: a.x * b.y - a.y * b.x,
  };
}

/** A single closed ribbon. Its strands share a surface, including at crossings. */
function makeRibbon(): Section[] {
  const curve = (t: number): Vector => ({
    x: (1.84 + 0.7 * Math.cos(3 * t)) * Math.cos(2 * t),
    y: (1.84 + 0.7 * Math.cos(3 * t)) * Math.sin(2 * t),
    z: 0.9 * Math.sin(3 * t),
  });

  return Array.from({ length: SECTION_COUNT + 1 }, (_, index) => {
    const t = (index / SECTION_COUNT) * TAU;
    const center = curve(t);
    const before = curve(t - 0.002);
    const after = curve(t + 0.002);
    const tangent = normalize(subtract(after, before));
    const curvature = normalize({
      x: after.x + before.x - 2 * center.x,
      y: after.y + before.y - 2 * center.y,
      z: after.z + before.z - 2 * center.z,
    });
    const binormal = normalize(cross(tangent, curvature));
    const normal = normalize(cross(binormal, tangent));
    const twist = t + 0.32 * Math.sin(3 * t);
    const width = 0.39 + 0.045 * Math.cos(3 * t);
    const across = {
      x: normal.x * Math.cos(twist) + binormal.x * Math.sin(twist),
      y: normal.y * Math.cos(twist) + binormal.y * Math.sin(twist),
      z: normal.z * Math.cos(twist) + binormal.z * Math.sin(twist),
    };

    return {
      left: {
        x: center.x - across.x * width,
        y: center.y - across.y * width,
        z: center.z - across.z * width,
      },
      right: {
        x: center.x + across.x * width,
        y: center.y + across.y * width,
        z: center.z + across.z * width,
      },
      normal: normalize(cross(tangent, across)),
    };
  });
}

const ribbon = makeRibbon();

export function ContextSculpture() {
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const toggleRef = useRef<(() => void) | null>(null);
  const [playing, setPlaying] = useState<boolean | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    const context = canvas?.getContext('2d', { alpha: true });
    if (!container || !canvas || !context) return;

    const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
    let enabled = !preference.matches;
    let visible = true;
    let width = 0;
    let height = 0;
    let frame = 0;
    let elapsed = 0;
    let previousTime = 0;
    let pointerX = 0;
    let pointerY = 0;
    let easedX = 0;
    let easedY = 0;
    let disposed = false;

    const draw = () => {
      if (!width || !height) return;
      const time = elapsed * 0.00013;
      const xAngle = 0.56 + Math.sin(time * 0.7) * 0.13 + easedY * 0.08;
      const yAngle = -0.24 + Math.sin(time * 0.54) * 0.24 + easedX * 0.1;
      const zAngle = -0.26 + Math.sin(time * 0.38) * 0.075;
      const sx = Math.sin(xAngle);
      const cx = Math.cos(xAngle);
      const sy = Math.sin(yAngle);
      const cy = Math.cos(yAngle);
      const sz = Math.sin(zAngle);
      const cz = Math.cos(zAngle);
      const size = Math.min(width / 6.65, height / 6.3);

      const rotate = (point: Vector): Vector => {
        const y = point.y * cx - point.z * sx;
        const z = point.y * sx + point.z * cx;
        const x = point.x * cy + z * sy;
        return {
          x: x * cz - y * sz,
          y: x * sz + y * cz,
          z: -point.x * sy + z * cy,
        };
      };

      const project = (point: Vector): Projection => {
        const rotated = rotate(point);
        const perspective = 10 / (10 - rotated.z);
        return {
          x: width * 0.5 + rotated.x * size * perspective,
          y: height * 0.47 + rotated.y * size * perspective,
          z: rotated.z,
          scale: perspective,
        };
      };

      const projected = ribbon.map((section) => ({
        left: project(section.left),
        right: project(section.right),
        normal: rotate(section.normal),
      }));
      const slices = Array.from({ length: SECTION_COUNT }, (_, index) => ({
        index,
        depth:
          (projected[index].left.z +
            projected[index].right.z +
            projected[index + 1].left.z +
            projected[index + 1].right.z) /
          4,
      })).sort((a, b) => a.depth - b.depth);

      context.clearRect(0, 0, width, height);
      context.lineCap = 'round';
      context.lineJoin = 'round';

      for (const slice of slices) {
        const a = projected[slice.index];
        const b = projected[slice.index + 1];
        const light = Math.abs(
          a.normal.x * -0.25 + a.normal.y * -0.4 + a.normal.z * 0.8,
        );
        const shade = Math.min(
          1,
          Math.max(0, light * 0.72 + (slice.depth + 3) * 0.045),
        );

        // Opaque surface underneath the fine lines gives the woven form real depth.
        context.fillStyle = `rgb(${Math.round(199 + shade * 46)}, ${Math.round(198 + shade * 46)}, ${Math.round(240 + shade * 14)})`;
        context.beginPath();
        context.moveTo(a.left.x, a.left.y);
        context.lineTo(a.right.x, a.right.y);
        context.lineTo(b.right.x, b.right.y);
        context.lineTo(b.left.x, b.left.y);
        context.closePath();
        context.fill();

        context.strokeStyle = `rgb(${Math.round(47 + shade * 48)}, ${Math.round(40 + shade * 43)}, ${Math.round(171 + shade * 66)})`;
        context.lineWidth = Math.max(0.46, size * 0.011) * a.left.scale;
        context.beginPath();
        for (let strand = 0; strand <= STRAND_COUNT; strand += 1) {
          const fraction = strand / STRAND_COUNT;
          context.moveTo(
            a.left.x + (a.right.x - a.left.x) * fraction,
            a.left.y + (a.right.y - a.left.y) * fraction,
          );
          context.lineTo(
            b.left.x + (b.right.x - b.left.x) * fraction,
            b.left.y + (b.right.y - b.left.y) * fraction,
          );
        }
        context.stroke();
      }
    };

    const tick = (timestamp: number) => {
      if (disposed || !enabled || !visible || document.hidden) return;
      if (!previousTime) previousTime = timestamp;
      const delta = timestamp - previousTime;
      // A quiet sculpture does not need to occupy a full 60/120 Hz frame budget.
      if (delta >= 1000 / 30) {
        elapsed += Math.min(delta, 80);
        previousTime = timestamp;
        easedX += (pointerX - easedX) * 0.055;
        easedY += (pointerY - easedY) * 0.055;
        draw();
      }
      frame = window.requestAnimationFrame(tick);
    };

    const synchronize = () => {
      window.cancelAnimationFrame(frame);
      previousTime = 0;
      if (enabled && visible && !document.hidden) {
        frame = window.requestAnimationFrame(tick);
      }
    };

    const resize = () => {
      const bounds = container.getBoundingClientRect();
      width = bounds.width;
      height = bounds.height;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      draw();
    };

    const onPreferenceChange = () => {
      enabled = !preference.matches;
      setPlaying(enabled);
      synchronize();
    };

    const onPointerMove = (event: PointerEvent) => {
      if (!enabled || event.pointerType === 'touch') return;
      const bounds = container.getBoundingClientRect();
      pointerX = ((event.clientX - bounds.left) / bounds.width - 0.5) * 2;
      pointerY = ((event.clientY - bounds.top) / bounds.height - 0.5) * 2;
    };

    const onPointerLeave = () => {
      pointerX = 0;
      pointerY = 0;
    };

    toggleRef.current = () => {
      enabled = !enabled;
      setPlaying(enabled);
      synchronize();
    };

    const resizeObserver = new ResizeObserver(resize);
    const intersectionObserver = new IntersectionObserver(
      ([entry]) => {
        visible = entry.isIntersecting;
        synchronize();
      },
      { threshold: 0.01 },
    );

    resize();
    setPlaying(enabled);
    resizeObserver.observe(container);
    intersectionObserver.observe(container);
    preference.addEventListener('change', onPreferenceChange);
    document.addEventListener('visibilitychange', synchronize);
    container.addEventListener('pointermove', onPointerMove, { passive: true });
    container.addEventListener('pointerleave', onPointerLeave);
    synchronize();

    return () => {
      disposed = true;
      window.cancelAnimationFrame(frame);
      resizeObserver.disconnect();
      intersectionObserver.disconnect();
      preference.removeEventListener('change', onPreferenceChange);
      document.removeEventListener('visibilitychange', synchronize);
      container.removeEventListener('pointermove', onPointerMove);
      container.removeEventListener('pointerleave', onPointerLeave);
      toggleRef.current = null;
    };
  }, []);

  return (
    <div ref={containerRef} className={styles.sculpture}>
      <canvas ref={canvasRef} className={styles.canvas} aria-hidden="true" />
      <button
        type="button"
        className={styles.motionToggle}
        onClick={() => toggleRef.current?.()}
        style={{ visibility: playing === null ? 'hidden' : 'visible' }}
      >
        <svg viewBox="0 0 12 12" fill="none" aria-hidden="true">
          {playing ? (
            <>
              <path d="M4 3v6M8 3v6" stroke="currentColor" strokeWidth="1.25" />
            </>
          ) : (
            <path d="m4 2.5 5 3.5-5 3.5v-7Z" fill="currentColor" />
          )}
        </svg>
        {playing ? 'Pause motion' : 'Play motion'}
      </button>
    </div>
  );
}
