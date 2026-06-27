'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch, API_URL } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ArrowLeft, Loader2, Copy, Check, Slack, Mail } from 'lucide-react';

interface Connector {
  id: string;
  customer_id: string;
  channel: string;
  enabled: boolean;
  webhook_url: string;
  has_signing_secret: boolean;
  has_bot_token: boolean;
  routing_ref?: string | null;
  config?: { keywords?: string[]; trigger?: string; support_channels?: string[] } | null;
  status: string;
  last_verified_at?: string | null;
}

const CHANNELS = [
  { key: 'slack', label: 'Slack', icon: Slack, needsSecret: true },
  { key: 'gmail', label: 'Gmail', icon: Mail, needsSecret: false },
] as const;

const STATUS_COLOR: Record<string, string> = {
  connected: '#10B981', not_configured: '#94A3B8', error: '#EF4444',
};

export default function ConnectorsPage() {
  const { customerId } = useParams<{ customerId: string }>();
  const { data, isLoading, refetch } = useQuery<Connector[]>({
    queryKey: ['support-connectors', customerId],
    queryFn: () => apiFetch<Connector[]>(`/support/customers/${customerId}/connectors`),
  });

  const byChannel = (ch: string) => (data ?? []).find((c) => c.channel === ch);

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <div>
        <Link href="/support">
          <Button variant="ghost" size="sm" className="-ml-2 gap-1.5">
            <ArrowLeft className="h-4 w-4" /> Back to customers
          </Button>
        </Link>
        <h1 className="mt-2 text-2xl font-bold">Connectors</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Configure each channel for this customer. Paste the webhook URL into the provider, store the secret, then enable.
        </p>
      </div>

      {isLoading && (
        <div className="flex items-center justify-center py-12 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading…
        </div>
      )}

      {!isLoading && CHANNELS.map((ch) => (
        <ConnectorCard
          key={ch.key}
          channelDef={ch}
          customerId={customerId}
          connector={byChannel(ch.key)}
          onSaved={refetch}
        />
      ))}
    </div>
  );
}

function ConnectorCard({
  channelDef, customerId, connector, onSaved,
}: {
  channelDef: typeof CHANNELS[number];
  customerId: string;
  connector?: Connector;
  onSaved: () => void;
}) {
  const Icon = channelDef.icon;
  const [secret, setSecret] = useState('');
  const [keywords, setKeywords] = useState((connector?.config?.keywords || []).join(', '));
  const [trigger, setTrigger] = useState(connector?.config?.trigger || '');
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const status = connector?.status || 'not_configured';
  const fullUrl = connector ? `${API_URL}${connector.webhook_url}` : null;

  async function save(enabledOverride?: boolean) {
    setSaving(true);
    setError(null);
    try {
      const body: any = {
        channel: channelDef.key,
        config: {
          keywords: keywords.split(',').map((k) => k.trim()).filter(Boolean),
          trigger: trigger.trim() || undefined,
        },
      };
      if (enabledOverride !== undefined) body.enabled = enabledOverride;
      if (secret.trim()) body.signing_secret = secret.trim();
      await apiFetch(`/support/customers/${customerId}/connectors`, {
        method: 'PUT', body: JSON.stringify(body),
      });
      setSecret('');
      onSaved();
    } catch (e: any) {
      setError(e.message || 'Failed to save');
    } finally {
      setSaving(false);
    }
  }

  async function copyUrl() {
    if (!fullUrl) return;
    await navigator.clipboard.writeText(fullUrl);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <Card>
      <CardContent className="space-y-4 pt-6">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Icon className="h-5 w-5" />
            <span className="font-semibold">{channelDef.label}</span>
            <Badge variant="outline" className="text-[11px] capitalize"
                   style={{ borderColor: STATUS_COLOR[status], color: STATUS_COLOR[status] }}>
              {status.replace('_', ' ')}
            </Badge>
          </div>
          {connector && (
            <Button
              size="sm"
              variant={connector.enabled ? 'secondary' : 'default'}
              disabled={saving}
              onClick={() => save(!connector.enabled)}
            >
              {connector.enabled ? 'Disable' : 'Enable'}
            </Button>
          )}
        </div>

        {fullUrl && (
          <div className="space-y-1">
            <label className="text-xs font-medium">Webhook URL (paste into {channelDef.label})</label>
            <div className="flex items-center gap-2">
              <code className="flex-1 truncate rounded bg-muted px-2 py-1.5 text-xs">{fullUrl}</code>
              <Button size="sm" variant="outline" onClick={copyUrl} className="gap-1.5">
                {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              </Button>
            </div>
          </div>
        )}

        {channelDef.needsSecret && (
          <div className="space-y-1">
            <label className="text-xs font-medium">
              Signing secret {connector?.has_signing_secret && <span className="text-green-600">(set)</span>}
            </label>
            <Input type="password" value={secret} onChange={(e) => setSecret(e.target.value)}
                   placeholder={connector?.has_signing_secret ? '•••••• (leave blank to keep)' : 'paste Slack signing secret'}
                   className="h-9" />
          </div>
        )}
        {!channelDef.needsSecret && (
          <p className="text-xs text-muted-foreground">
            Gmail uses OAuth — “Connect with Google” flow is wired in a follow-up. Save config + enable to provision the webhook URL.
          </p>
        )}

        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1">
            <label className="text-xs font-medium">Issue keywords (comma-sep)</label>
            <Input value={keywords} onChange={(e) => setKeywords(e.target.value)}
                   placeholder="bug, broken, error, outage" className="h-9" />
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium">Trigger token</label>
            <Input value={trigger} onChange={(e) => setTrigger(e.target.value)}
                   placeholder="/issue" className="h-9" />
          </div>
        </div>

        {error && <div className="text-xs text-red-600">{error}</div>}

        <div className="flex justify-end">
          <Button size="sm" onClick={() => save()} disabled={saving} className="gap-1.5">
            {saving && <Loader2 className="h-4 w-4 animate-spin" />}
            {connector ? 'Save changes' : 'Create connector'}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
