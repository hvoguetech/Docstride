'use client';

import React, { useEffect, useRef, useState, useCallback } from 'react';

// Frappe Gantt types
interface FrappeTask {
  id: string;
  name: string;
  start: string; // YYYY-MM-DD
  end: string;   // YYYY-MM-DD
  progress: number; // 0-100
  dependencies?: string; // comma-separated IDs
  custom_class?: string;
}

type ViewMode = 'Quarter Day' | 'Half Day' | 'Day' | 'Week' | 'Month' | 'Year';

export interface GanttTask {
  id: string;
  name: string;
  start: Date;
  end: Date;
  progress: number;
  dependencies?: string[];
  type?: 'task' | 'milestone' | 'project';
  color?: string;
  assignee?: string;
  priority?: 'low' | 'normal' | 'high' | 'critical';
  state?: 'open' | 'closed';
}

interface GanttChartProps {
  tasks: GanttTask[];
  viewMode?: ViewMode;
  onTaskClick?: (task: GanttTask) => void;
  onDateChange?: (task: GanttTask, start: Date, end: Date) => void;
  onProgressChange?: (task: GanttTask, progress: number) => void;
}

function formatDate(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function GanttChart({
  tasks,
  viewMode = 'Week',
  onTaskClick,
  onDateChange,
  onProgressChange,
}: GanttChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const ganttRef = useRef<any>(null);
  const [loaded, setLoaded] = useState(false);
  const tasksRef = useRef(tasks);
  tasksRef.current = tasks;

  const onTaskClickRef = useRef(onTaskClick);
  onTaskClickRef.current = onTaskClick;
  const onDateChangeRef = useRef(onDateChange);
  onDateChangeRef.current = onDateChange;
  const onProgressChangeRef = useRef(onProgressChange);
  onProgressChangeRef.current = onProgressChange;

  useEffect(() => {
    if (!containerRef.current || tasks.length === 0) return;

    let cancelled = false;

    async function init() {
      // Dynamically import frappe-gantt (SSR-safe)
      const FrappeGantt = (await import('frappe-gantt')).default;

      // CSS is injected via styled jsx below

      if (cancelled || !containerRef.current) return;

      // Convert tasks to Frappe format
      const frappeTasks: FrappeTask[] = tasksRef.current.map((t) => ({
        id: t.id,
        name: t.name,
        start: formatDate(t.start),
        end: formatDate(t.end),
        progress: t.progress,
        dependencies: t.dependencies?.join(', ') || '',
        custom_class: t.priority === 'critical'
          ? 'bar-critical'
          : t.priority === 'high'
          ? 'bar-high'
          : t.state === 'closed'
          ? 'bar-closed'
          : '',
      }));

      // Clear container
      containerRef.current.innerHTML = '';

      // Create Gantt instance
      ganttRef.current = new FrappeGantt(containerRef.current, frappeTasks, {
        view_mode: viewMode,
        date_format: 'YYYY-MM-DD',
        popup_trigger: 'click',
        on_click: (task: FrappeTask) => {
          const original = tasksRef.current.find((t) => t.id === task.id);
          if (original && onTaskClickRef.current) {
            onTaskClickRef.current(original);
          }
        },
        on_date_change: (task: FrappeTask, start: Date, end: Date) => {
          const original = tasksRef.current.find((t) => t.id === task.id);
          if (original && onDateChangeRef.current) {
            onDateChangeRef.current(original, start, end);
          }
        },
        on_progress_change: (task: FrappeTask, progress: number) => {
          const original = tasksRef.current.find((t) => t.id === task.id);
          if (original && onProgressChangeRef.current) {
            onProgressChangeRef.current(original, progress);
          }
        },
        custom_popup_html: (task: FrappeTask) => {
          const original = tasksRef.current.find((t) => t.id === task.id);
          const priorityBadge = original?.priority
            ? `<span class="gantt-popup-badge gantt-popup-${original.priority}">${original.priority}</span>`
            : '';
          const assigneeLine = original?.assignee
            ? `<p class="gantt-popup-assignee">Assigned to: ${original.assignee}</p>`
            : '';
          return `
            <div class="gantt-popup-wrapper">
              <div class="gantt-popup-title">${task.name} ${priorityBadge}</div>
              ${assigneeLine}
              <p class="gantt-popup-subtitle">${task.start} → ${task.end}</p>
              <p class="gantt-popup-progress">Progress: ${Math.round(task.progress)}%</p>
            </div>
          `;
        },
      });

      setLoaded(true);
    }

    init();

    return () => {
      cancelled = true;
    };
  }, [tasks.length]); // Re-init when task count changes

  // Update view mode
  useEffect(() => {
    if (ganttRef.current && loaded) {
      try {
        ganttRef.current.change_view_mode(viewMode);
      } catch {
        // Ignore if view mode change fails
      }
    }
  }, [viewMode, loaded]);

  if (tasks.length === 0) {
    return (
      <div className="flex items-center justify-center h-64 border rounded-lg bg-muted/20">
        <p className="text-muted-foreground">No tasks to display in Gantt chart</p>
      </div>
    );
  }

  return (
    <>
      <style jsx global>{`
        .gantt-container {
          overflow-x: auto;
          border-radius: 0.5rem;
          border: 1px solid hsl(var(--border));
        }
        .gantt-container .grid-header {
          fill: hsl(var(--muted));
          stroke: hsl(var(--border));
        }
        .gantt-container .grid-row {
          fill: hsl(var(--background));
        }
        .gantt-container .grid-row:nth-child(even) {
          fill: hsl(var(--muted) / 0.3);
        }
        .gantt-container .row-line {
          stroke: hsl(var(--border));
        }
        .gantt-container .tick {
          stroke: hsl(var(--border) / 0.5);
        }
        .gantt-container .today-highlight {
          fill: hsl(var(--primary) / 0.08);
        }
        .gantt-container .bar {
          fill: hsl(var(--primary));
          stroke: hsl(var(--primary));
        }
        .gantt-container .bar-progress {
          fill: hsl(var(--primary) / 0.8);
        }
        .gantt-container .bar-label {
          fill: hsl(var(--primary-foreground));
          font-size: 12px;
          font-weight: 500;
          dominant-baseline: central;
        }
        .gantt-container .bar-wrapper:hover .bar {
          fill: hsl(var(--primary) / 0.85);
        }
        .gantt-container .bar-wrapper.bar-critical .bar {
          fill: #DC2626;
          stroke: #DC2626;
        }
        .gantt-container .bar-wrapper.bar-critical .bar-progress {
          fill: #B91C1C;
        }
        .gantt-container .bar-wrapper.bar-high .bar {
          fill: #F59E0B;
          stroke: #F59E0B;
        }
        .gantt-container .bar-wrapper.bar-high .bar-progress {
          fill: #D97706;
        }
        .gantt-container .bar-wrapper.bar-closed .bar {
          fill: #64748B;
          stroke: #64748B;
          opacity: 0.6;
        }
        .gantt-container .bar-wrapper.bar-closed .bar-progress {
          fill: #475569;
        }
        .gantt-container .handle-group {
          cursor: ew-resize;
        }
        .gantt-container .arrow {
          stroke: hsl(var(--muted-foreground));
          stroke-width: 1.5;
          fill: none;
        }
        .gantt-container .upper-text, .gantt-container .lower-text {
          fill: hsl(var(--foreground));
          font-size: 12px;
        }
        /* Popup */
        .gantt-popup-wrapper {
          padding: 12px 16px;
          min-width: 200px;
        }
        .gantt-popup-title {
          font-weight: 600;
          font-size: 14px;
          margin-bottom: 4px;
          display: flex;
          align-items: center;
          gap: 8px;
        }
        .gantt-popup-subtitle {
          font-size: 12px;
          color: hsl(var(--muted-foreground));
          margin: 2px 0;
        }
        .gantt-popup-progress {
          font-size: 12px;
          color: hsl(var(--muted-foreground));
          margin: 2px 0;
        }
        .gantt-popup-assignee {
          font-size: 12px;
          color: hsl(var(--muted-foreground));
          margin: 2px 0;
        }
        .gantt-popup-badge {
          font-size: 10px;
          padding: 1px 6px;
          border-radius: 9999px;
          font-weight: 600;
          text-transform: uppercase;
        }
        .gantt-popup-critical {
          background: #FEE2E2;
          color: #DC2626;
        }
        .gantt-popup-high {
          background: #FEF3C7;
          color: #D97706;
        }
        .gantt-popup-normal {
          background: #E0F2FE;
          color: #0284C7;
        }
        .gantt-popup-low {
          background: #F1F5F9;
          color: #64748B;
        }
        .popup-wrapper {
          background: hsl(var(--popover));
          border: 1px solid hsl(var(--border));
          border-radius: 0.5rem;
          box-shadow: 0 4px 6px -1px rgb(0 0 0 / 0.1);
          color: hsl(var(--popover-foreground));
        }
      `}</style>
      <div ref={containerRef} className="gantt-container" />
    </>
  );
}