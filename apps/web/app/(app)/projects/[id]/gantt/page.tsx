'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState, useMemo } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { GanttChart, type GanttTask } from '@/components/gantt/gantt-chart';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  Kanban,
  BarChart3,
  ChevronDown,
  Calendar,
  Filter,
  ArrowLeft,
  CheckCircle,
  AlertCircle,
  Clock,
  Users,
  Target,
} from 'lucide-react';
import Link from 'next/link';

type ViewMode = 'Quarter Day' | 'Half Day' | 'Day' | 'Week' | 'Month' | 'Year';

// Mock data — matches the issues/project data from other pages
const mockTasks: GanttTask[] = [
  {
    id: 'task-1',
    name: 'Implement user registration flow',
    start: new Date(2024, 0, 5),
    end: new Date(2024, 0, 12),
    progress: 100,
    priority: 'high',
    assignee: 'alice',
    state: 'closed',
    type: 'task',
  },
  {
    id: 'task-2',
    name: 'Fix login redirect bug',
    start: new Date(2024, 0, 8),
    end: new Date(2024, 0, 10),
    progress: 100,
    dependencies: ['task-1'],
    priority: 'critical',
    assignee: 'bob',
    state: 'closed',
    type: 'task',
  },
  {
    id: 'task-3',
    name: 'Add OAuth2 Google Sign-In',
    start: new Date(2024, 0, 13),
    end: new Date(2024, 1, 2),
    progress: 35,
    dependencies: ['task-1'],
    priority: 'high',
    assignee: 'charlie',
    state: 'open',
    type: 'task',
  },
  {
    id: 'task-4',
    name: 'Implement dark mode',
    start: new Date(2024, 0, 15),
    end: new Date(2024, 1, 5),
    progress: 20,
    priority: 'normal',
    assignee: 'bob',
    state: 'open',
    type: 'task',
  },
  {
    id: 'task-5',
    name: 'Improve mobile performance',
    start: new Date(2024, 0, 18),
    end: new Date(2024, 1, 10),
    progress: 45,
    priority: 'high',
    assignee: 'alice',
    state: 'open',
    type: 'task',
  },
  {
    id: 'task-6',
    name: 'Write API documentation',
    start: new Date(2024, 1, 1),
    end: new Date(2024, 1, 20),
    progress: 10,
    priority: 'normal',
    assignee: 'alice',
    state: 'open',
    type: 'task',
  },
  {
    id: 'task-7',
    name: 'Two-factor authentication',
    start: new Date(2024, 1, 5),
    end: new Date(2024, 2, 1),
    progress: 0,
    dependencies: ['task-3'],
    priority: 'normal',
    state: 'open',
    type: 'task',
  },
  {
    id: 'task-8',
    name: 'Keyboard shortcuts',
    start: new Date(2024, 1, 10),
    end: new Date(2024, 1, 25),
    progress: 0,
    priority: 'low',
    state: 'open',
    type: 'task',
  },
  {
    id: 'task-9',
    name: 'Fix memory leak in file upload',
    start: new Date(2024, 0, 20),
    end: new Date(2024, 0, 28),
    progress: 60,
    priority: 'critical',
    assignee: 'charlie',
    state: 'open',
    type: 'task',
  },
  {
    id: 'task-10',
    name: 'Set up CI/CD pipeline',
    start: new Date(2024, 0, 22),
    end: new Date(2024, 1, 8),
    progress: 40,
    dependencies: ['task-1'],
    priority: 'normal',
    assignee: 'alice',
    state: 'open',
    type: 'task',
  },
  {
    id: 'task-11',
    name: 'Responsive design overhaul',
    start: new Date(2024, 1, 12),
    end: new Date(2024, 2, 5),
    progress: 0,
    dependencies: ['task-4'],
    priority: 'normal',
    assignee: 'bob',
    state: 'open',
    type: 'task',
  },
  {
    id: 'task-12',
    name: 'Database migration optimization',
    start: new Date(2024, 1, 15),
    end: new Date(2024, 1, 22),
    progress: 0,
    priority: 'high',
    state: 'open',
    type: 'task',
  },
];

const viewModeOptions: { label: string; value: ViewMode }[] = [
  { label: 'Day', value: 'Day' },
  { label: 'Week', value: 'Week' },
  { label: 'Month', value: 'Month' },
  { label: 'Year', value: 'Year' },
];

const filterOptions = [
  { label: 'All Tasks', value: 'all' },
  { label: 'Open Only', value: 'open' },
  { label: 'Closed Only', value: 'closed' },
  { label: 'Critical Priority', value: 'critical' },
  { label: 'High Priority', value: 'high' },
  { label: 'Assigned', value: 'assigned' },
  { label: 'Unassigned', value: 'unassigned' },
];

export default function GanttViewPage() {
  const params = useParams();
  const router = useRouter();
  const projectId = params.id as string;

  const [viewMode, setViewMode] = useState<ViewMode>('Week');
  const [filter, setFilter] = useState('all');
  const [selectedTask, setSelectedTask] = useState<GanttTask | null>(null);

  const filteredTasks = useMemo(() => {
    switch (filter) {
      case 'open':
        return mockTasks.filter((t) => t.state === 'open');
      case 'closed':
        return mockTasks.filter((t) => t.state === 'closed');
      case 'critical':
        return mockTasks.filter((t) => t.priority === 'critical');
      case 'high':
        return mockTasks.filter((t) => t.priority === 'high' || t.priority === 'critical');
      case 'assigned':
        return mockTasks.filter((t) => t.assignee);
      case 'unassigned':
        return mockTasks.filter((t) => !t.assignee);
      default:
        return mockTasks;
    }
  }, [filter]);

  // Stats
  const totalTasks = mockTasks.length;
  const completedTasks = mockTasks.filter((t) => t.state === 'closed').length;
  const overallProgress = Math.round(
    mockTasks.reduce((sum, t) => sum + t.progress, 0) / totalTasks
  );
  const criticalCount = mockTasks.filter(
    (t) => t.priority === 'critical' && t.state === 'open'
  ).length;

  const breadcrumbs = [
    { title: 'Projects', href: '/projects' },
    { title: 'Q1 2024 Planning', href: `/projects/${projectId}` },
    { title: 'Gantt Chart', isCurrentPage: true },
  ];

  return (
    <div className="min-h-screen bg-background">
      <div className="container mx-auto px-4 py-4">
        <Breadcrumb items={breadcrumbs} />
      </div>

      <div className="container mx-auto px-4 py-2 space-y-4">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold flex items-center gap-2">
              <BarChart3 className="h-6 w-6" />
              Gantt Chart — Q1 2024 Planning
            </h1>
            <p className="text-sm text-muted-foreground mt-1">
              Timeline view of all project tasks with dependencies
            </p>
          </div>
          <div className="flex items-center gap-2">
            {/* View toggle: Kanban / Gantt */}
            <div className="flex border rounded-lg overflow-hidden">
              <Link
                href={`/projects/${projectId}`}
                className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium hover:bg-muted text-muted-foreground transition-colors"
              >
                <Kanban className="h-4 w-4" />
                Board
              </Link>
              <span className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium bg-primary text-primary-foreground border-l">
                <BarChart3 className="h-4 w-4" />
                Gantt
              </span>
            </div>
          </div>
        </div>

        {/* Stats cards */}
        <div className="grid grid-cols-4 gap-3">
          <Card className="p-3">
            <div className="flex items-center gap-2">
              <Target className="h-4 w-4 text-muted-foreground" />
              <span className="text-sm text-muted-foreground">Tasks</span>
            </div>
            <p className="text-xl font-bold mt-1">
              {completedTasks}/{totalTasks}
            </p>
          </Card>
          <Card className="p-3">
            <div className="flex items-center gap-2">
              <Clock className="h-4 w-4 text-muted-foreground" />
              <span className="text-sm text-muted-foreground">Progress</span>
            </div>
            <p className="text-xl font-bold mt-1">{overallProgress}%</p>
          </Card>
          <Card className="p-3">
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 text-red-500" />
              <span className="text-sm text-muted-foreground">Critical</span>
            </div>
            <p className="text-xl font-bold mt-1">{criticalCount}</p>
          </Card>
          <Card className="p-3">
            <div className="flex items-center gap-2">
              <Users className="h-4 w-4 text-muted-foreground" />
              <span className="text-sm text-muted-foreground">Assignees</span>
            </div>
            <p className="text-xl font-bold mt-1">
              {new Set(mockTasks.filter((t) => t.assignee).map((t) => t.assignee)).size}
            </p>
          </Card>
        </div>

        {/* Toolbar */}
        <div className="flex items-center justify-between border-b pb-3">
          <div className="flex items-center gap-2">
            {/* View mode selector */}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" size="sm">
                  <Calendar className="h-4 w-4 mr-1" />
                  {viewMode}
                  <ChevronDown className="h-3 w-3 ml-1" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                {viewModeOptions.map((opt) => (
                  <DropdownMenuItem
                    key={opt.value}
                    onClick={() => setViewMode(opt.value)}
                  >
                    {opt.label}
                    {viewMode === opt.value && (
                      <CheckCircle className="h-3 w-3 ml-auto text-primary" />
                    )}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>

            {/* Filter */}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" size="sm">
                  <Filter className="h-4 w-4 mr-1" />
                  {filterOptions.find((f) => f.value === filter)?.label}
                  <ChevronDown className="h-3 w-3 ml-1" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                {filterOptions.map((opt) => (
                  <DropdownMenuItem
                    key={opt.value}
                    onClick={() => setFilter(opt.value)}
                  >
                    {opt.label}
                    {filter === opt.value && (
                      <CheckCircle className="h-3 w-3 ml-auto text-primary" />
                    )}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>

          <div className="flex items-center gap-3 text-sm text-muted-foreground">
            <div className="flex items-center gap-1">
              <div className="h-3 w-3 rounded-sm bg-primary" />
              <span>Normal</span>
            </div>
            <div className="flex items-center gap-1">
              <div className="h-3 w-3 rounded-sm bg-amber-500" />
              <span>High</span>
            </div>
            <div className="flex items-center gap-1">
              <div className="h-3 w-3 rounded-sm bg-red-600" />
              <span>Critical</span>
            </div>
            <div className="flex items-center gap-1">
              <div className="h-3 w-3 rounded-sm bg-slate-400 opacity-60" />
              <span>Closed</span>
            </div>
          </div>
        </div>

        {/* Gantt Chart */}
        <GanttChart
          tasks={filteredTasks}
          viewMode={viewMode}
          onTaskClick={(task) => setSelectedTask(task)}
          onDateChange={(task, start, end) => {
            console.log('Date changed:', task.name, start, end);
          }}
          onProgressChange={(task, progress) => {
            console.log('Progress changed:', task.name, progress);
          }}
        />

        {/* Selected task details */}
        {selectedTask && (
          <Card className="mt-4">
            <CardHeader className="pb-3">
              <div className="flex items-center justify-between">
                <CardTitle className="text-base">{selectedTask.name}</CardTitle>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setSelectedTask(null)}
                >
                  Close
                </Button>
              </div>
            </CardHeader>
            <CardContent>
              <div className="flex items-center gap-4 text-sm">
                <Badge
                  variant={selectedTask.state === 'closed' ? 'secondary' : 'default'}
                >
                  {selectedTask.state}
                </Badge>
                {selectedTask.priority && (
                  <Badge
                    variant="outline"
                    className={
                      selectedTask.priority === 'critical'
                        ? 'border-red-500 text-red-600'
                        : selectedTask.priority === 'high'
                        ? 'border-amber-500 text-amber-600'
                        : ''
                    }
                  >
                    {selectedTask.priority}
                  </Badge>
                )}
                <span className="text-muted-foreground">
                  {formatDate(selectedTask.start)} — {formatDate(selectedTask.end)}
                </span>
                <span className="text-muted-foreground">
                  Progress: {selectedTask.progress}%
                </span>
                {selectedTask.assignee && (
                  <span className="text-muted-foreground">
                    Assigned to: {selectedTask.assignee}
                  </span>
                )}
                {selectedTask.dependencies && selectedTask.dependencies.length > 0 && (
                  <span className="text-muted-foreground">
                    Depends on: {selectedTask.dependencies.join(', ')}
                  </span>
                )}
              </div>
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}
