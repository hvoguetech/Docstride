'use client';

import { useEffect, useState } from 'react';
import { doltQuery } from '@/lib/dolt';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Skeleton } from '@/components/ui/skeleton';
import {
  FileText,
  Package,
  Bot,
  CheckCircle,
  AlertCircle,
  Clock,
  Settings,
  ArrowRight,
} from 'lucide-react';
import Link from 'next/link';

interface DashboardData {
  stats: { total: number; open: number; in_progress: number; closed: number; blocked: number; epics: number; releases: number };
  recent_activity: any[];
  specs: any[];
  releases: any[];
}

export default function DashboardPage() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    doltQuery<DashboardData>('alice', 'demo-project', '/dashboard')
      .then(setData)
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="container mx-auto px-4 py-8 space-y-8">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Dashboard</h1>
        <p className="text-muted-foreground">Spec-driven development — powered by Beads</p>
      </div>

      {loading ? (
        <>
          <Skeleton className="h-8 w-48" />
          <div className="grid gap-4 md:grid-cols-5">
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-24" />
            ))}
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            {Array.from({ length: 2 }).map((_, i) => (
              <Skeleton key={i} className="h-64" />
            ))}
          </div>
        </>
      ) : data ? (
        <>
          {/* Stats from Dolt */}
          <div className="grid gap-4 md:grid-cols-5">
            <Card className="p-4">
              <div className="flex items-center gap-2 text-sm text-muted-foreground"><FileText className="h-4 w-4" /> Specs</div>
              <p className="text-2xl font-bold mt-1">{data.stats.epics}</p>
            </Card>
            <Card className="p-4">
              <div className="flex items-center gap-2 text-sm text-muted-foreground"><AlertCircle className="h-4 w-4" /> Open</div>
              <p className="text-2xl font-bold mt-1">{data.stats.open}</p>
            </Card>
            <Card className="p-4">
              <div className="flex items-center gap-2 text-sm text-muted-foreground"><Clock className="h-4 w-4" /> In Progress</div>
              <p className="text-2xl font-bold mt-1 text-blue-600">{data.stats.in_progress}</p>
            </Card>
            <Card className="p-4">
              <div className="flex items-center gap-2 text-sm text-muted-foreground"><CheckCircle className="h-4 w-4" /> Closed</div>
              <p className="text-2xl font-bold mt-1 text-green-600">{data.stats.closed}</p>
            </Card>
            <Card className="p-4">
              <div className="flex items-center gap-2 text-sm text-muted-foreground"><Package className="h-4 w-4" /> Releases</div>
              <p className="text-2xl font-bold mt-1">{data.stats.releases}</p>
            </Card>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Specs from Dolt */}
            <Card>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <CardTitle className="flex items-center gap-2"><FileText className="h-5 w-5" /> Specs</CardTitle>
                  <Button variant="outline" size="sm" asChild><Link href="/alice/demo-project/docs">View All</Link></Button>
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                {data.specs.length > 0 ? data.specs.slice(0, 5).map((spec) => (
                  <div key={spec.id} className="flex items-center justify-between p-3 border rounded-lg hover:bg-muted/30">
                    <div className="flex items-center gap-3 min-w-0">
                      <FileText className="h-4 w-4 text-muted-foreground flex-shrink-0" />
                      <div className="min-w-0">
                        <p className="font-medium text-sm truncate">{spec.title}</p>
                        <p className="text-xs text-muted-foreground">{spec.sections_done}/{spec.sections_total} sections done{spec.locked ? ' · 🔒' : ''}</p>
                      </div>
                    </div>
                    <Badge variant={spec.status === 'closed' ? 'secondary' : 'default'} className="text-xs">{spec.status}</Badge>
                  </div>
                )) : (
                  <p className="text-sm text-muted-foreground py-4 text-center">No specs yet.</p>
                )}
              </CardContent>
            </Card>

            {/* Releases from Dolt */}
            <Card>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <CardTitle className="flex items-center gap-2"><Package className="h-5 w-5" /> Releases</CardTitle>
                  <Button variant="outline" size="sm" asChild><Link href="/alice/demo-project/releases">View All</Link></Button>
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                {data.releases.length > 0 ? data.releases.slice(0, 5).map((rel) => (
                  <Link key={rel.id} href={`/alice/demo-project/releases/${rel.id}`} className="block p-3 border rounded-lg hover:bg-muted/50 transition-colors cursor-pointer">
                    <div className="flex items-center justify-between mb-1">
                      <span className="font-medium text-sm">{rel.title}</span>
                      <Badge variant={rel.status === 'closed' ? 'secondary' : 'default'} className="text-xs">{rel.status}</Badge>
                    </div>
                    {rel.due_at && <p className="text-xs text-muted-foreground">Due: {rel.due_at}</p>}
                    <p className="text-xs text-muted-foreground">{rel.tasks_done}/{rel.tasks_total} tasks · {rel.progress}%</p>
                  </Link>
                )) : (
                  <p className="text-sm text-muted-foreground py-4 text-center">No releases yet.</p>
                )}
              </CardContent>
            </Card>

            {/* Activity from Dolt events */}
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2"><Bot className="h-5 w-5" /> Agent Activity</CardTitle>
                <CardDescription>From Beads events table</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2">
                {data.recent_activity.length > 0 ? data.recent_activity.slice(0, 8).map((e, i) => (
                  <div key={i} className="flex items-start gap-2 text-sm">
                    <div className="w-1.5 h-1.5 bg-primary rounded-full mt-2 flex-shrink-0" />
                    <span><strong>{e.actor || 'agent'}</strong> {e.event_type} {e.issue_title && `on ${e.issue_title}`}</span>
                  </div>
                )) : (
                  <p className="text-sm text-muted-foreground py-4 text-center">No activity yet.</p>
                )}
              </CardContent>
            </Card>

            {/* Quick Actions */}
            <Card>
              <CardHeader><CardTitle>Quick Actions</CardTitle></CardHeader>
              <CardContent className="space-y-3">
                <Button variant="outline" className="w-full justify-between" asChild>
                  <Link href="/alice/demo-project/docs"><span className="flex items-center gap-2"><FileText className="h-4 w-4" /> Specs & Documents</span><ArrowRight className="h-4 w-4" /></Link>
                </Button>
                <Button variant="outline" className="w-full justify-between" asChild>
                  <Link href="/alice/demo-project/releases"><span className="flex items-center gap-2"><Package className="h-4 w-4" /> Releases</span><ArrowRight className="h-4 w-4" /></Link>
                </Button>
                <Button variant="outline" className="w-full justify-between" asChild>
                  <Link href="/alice/demo-project/agent"><span className="flex items-center gap-2"><Bot className="h-4 w-4" /> Agent Dashboard</span><ArrowRight className="h-4 w-4" /></Link>
                </Button>
                <Button variant="outline" className="w-full justify-between" asChild>
                  <Link href="/settings"><span className="flex items-center gap-2"><Settings className="h-4 w-4" /> Settings</span><ArrowRight className="h-4 w-4" /></Link>
                </Button>
              </CardContent>
            </Card>
          </div>
        </>
      ) : (
        <div className="text-center py-12">
          <Bot className="h-12 w-12 text-muted-foreground mx-auto mb-4" />
          <h3 className="text-lg font-semibold">Could not connect to Beads</h3>
          <p className="text-muted-foreground mt-1">Make sure the backend is running and Dolt is initialized.</p>
        </div>
      )}
    </div>
  );
}