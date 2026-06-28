'use client';

import { useState, useEffect } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  Plus,
  Settings,
  Building2,
  FolderOpen,
  ExternalLink,
  Link2,
  Unlink,
  Loader2,
  Github,
  CheckCircle,
  Globe,
  Lock,
  RefreshCw,
  Download,
  AlertCircle,
  Check,
  Search,
  MessageSquare,
  Bell,
  Send,
  UserPlus,
  FilePlus,
  FileText,
  Rocket,
  Key,
  Copy,
  Database,
} from 'lucide-react';
import Link from 'next/link';

interface Workspace {
  id: string;
  name: string;
  slug: string;
  description: string;
  created_at: string;
}

interface Repository {
  id: string;
  name: string;
  description: string | null;
  visibility: string;
  owner?: { username: string } | null;
  github_owner: string | null;
  github_repo: string | null;
  github_url: string | null;
  github_default_branch: string | null;
}

interface GitHubRepo {
  id: number;
  name: string;
  full_name: string;
  description: string | null;
  private: boolean;
  html_url: string;
  default_branch: string;
  language: string | null;
  stargazers_count: number;
  updated_at: string;
}

export default function SettingsPage() {
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [repos, setRepos] = useState<Repository[]>([]);
  const [showLinkDialog, setShowLinkDialog] = useState(false);
  const [linkingRepo, setLinkingRepo] = useState<Repository | null>(null);
  const [githubOwner, setGithubOwner] = useState('');
  const [githubRepo, setGithubRepo] = useState('');

  // GitHub connection state
  const [githubToken, setGithubToken] = useState('');
  const [githubConnected, setGithubConnected] = useState(false);
  const [githubUsername, setGithubUsername] = useState('');
  const [showConnectDialog, setShowConnectDialog] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [connectError, setConnectError] = useState('');

  // Import repos state
  const [showImportDialog, setShowImportDialog] = useState(false);
  const [githubRepos, setGithubRepos] = useState<GitHubRepo[]>([]);
  const [loadingGithubRepos, setLoadingGithubRepos] = useState(false);
  const [importingRepoId, setImportingRepoId] = useState<number | null>(null);
  const [importedRepos, setImportedRepos] = useState<Set<string>>(new Set());
  const [repoSearch, setRepoSearch] = useState('');

  // Slack integration state
  const [slackWebhook, setSlackWebhook] = useState('');
  const [slackChannel, setSlackChannel] = useState('');
  const [slackEnabled, setSlackEnabled] = useState(true);
  const [slackSaving, setSlackSaving] = useState(false);
  const [slackSaved, setSlackSaved] = useState(false);
  const [slackTesting, setSlackTesting] = useState(false);
  const [slackTestSent, setSlackTestSent] = useState(false);
  const [slackTestError, setSlackTestError] = useState('');

  // Agent API key state
  const [apiKeyStatus, setApiKeyStatus] = useState<{ has_key: boolean; hint: string | null } | null>(null);
  const [generatedKey, setGeneratedKey] = useState<string | null>(null);
  const [keyBusy, setKeyBusy] = useState(false);
  const [keyCopied, setKeyCopied] = useState(false);

  useEffect(() => {
    apiFetch<{ has_key: boolean; hint: string | null }>('/auth/api-key')
      .then(setApiKeyStatus)
      .catch(() => setApiKeyStatus({ has_key: false, hint: null }));
  }, []);

  const generateApiKey = async () => {
    setKeyBusy(true);
    try {
      const res = await apiFetch<{ api_key: string; hint: string | null }>('/auth/api-key', { method: 'POST' });
      setGeneratedKey(res.api_key);
      setApiKeyStatus({ has_key: true, hint: res.hint });
      setKeyCopied(false);
    } catch {
      /* leave UI unchanged on failure */
    } finally {
      setKeyBusy(false);
    }
  };

  const revokeApiKey = async () => {
    if (!confirm('Revoke your agent API key? Any agent or MCP server using it will stop working.')) return;
    setKeyBusy(true);
    try {
      await apiFetch('/auth/api-key', { method: 'DELETE' });
      setApiKeyStatus({ has_key: false, hint: null });
      setGeneratedKey(null);
    } catch {
      /* no-op */
    } finally {
      setKeyBusy(false);
    }
  };

  const copyKey = () => {
    if (!generatedKey) return;
    navigator.clipboard.writeText(generatedKey).then(() => setKeyCopied(true), () => {});
  };

  // Object storage (BYO S3) — owner only. GET 403s for non-owners → card stays hidden.
  interface StorageCfg { endpoint_url: string; region: string; bucket: string; access_key_id: string; use_ssl: boolean; has_secret: boolean; configured: boolean }
  const [storage, setStorage] = useState<StorageCfg | null>(null);
  const [storageSecret, setStorageSecret] = useState('');
  const [storageBusy, setStorageBusy] = useState(false);
  const [storageMsg, setStorageMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [storageCanManage, setStorageCanManage] = useState(false);

  useEffect(() => {
    if (!workspace?.slug) return;
    apiFetch<StorageCfg>(`/workspaces/${workspace.slug}/storage`)
      .then((d) => { setStorage(d); setStorageCanManage(true); })
      .catch(() => setStorageCanManage(false));
  }, [workspace?.slug]);

  // KnowledgeHub (Onyx) — owner only (GET 403s for non-owners → card stays hidden).
  interface OnyxCfg { enabled: boolean; project: string; auto_index: boolean }
  const [onyx, setOnyx] = useState<OnyxCfg | null>(null);
  const [onyxBusy, setOnyxBusy] = useState(false);
  const [onyxMsg, setOnyxMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (!workspace?.slug) return;
    apiFetch<OnyxCfg>(`/workspaces/${workspace.slug}/onyx`)
      .then(setOnyx)
      .catch(() => setOnyx(null));
  }, [workspace?.slug]);

  const reindexOnyx = async () => {
    if (!workspace) return;
    setOnyxBusy(true); setOnyxMsg(null);
    try {
      const res = await apiFetch<{ project: string; total: number; indexed: number; skipped: number }>(
        `/workspaces/${workspace.slug}/onyx/reindex`, { method: 'POST' });
      setOnyxMsg({ ok: true, text: `Indexed ${res.indexed} of ${res.total} document(s) into "${res.project}" (${res.skipped} skipped).` });
    } catch (e: any) {
      setOnyxMsg({ ok: false, text: e.message || 'Reindex failed' });
    } finally { setOnyxBusy(false); }
  };

  // Slack app install ("Add to Slack") — owner only.
  interface SlackCfg { configured: boolean; connected: boolean; team_name?: string | null; authorize_url?: string | null }
  const [slackApp, setSlackApp] = useState<SlackCfg | null>(null);
  const loadSlackApp = () => {
    if (!workspace?.slug) return;
    apiFetch<SlackCfg>(`/workspaces/${workspace.slug}/slack-app`).then(setSlackApp).catch(() => setSlackApp(null));
  };
  useEffect(loadSlackApp, [workspace?.slug]);

  const disconnectSlack = async () => {
    if (!workspace) return;
    try {
      await apiFetch(`/workspaces/${workspace.slug}/slack-app`, { method: 'DELETE' });
      loadSlackApp();
    } catch { /* ignore */ }
  };

  const storageBody = () => {
    const b: any = {
      endpoint_url: storage!.endpoint_url, region: storage!.region, bucket: storage!.bucket,
      access_key_id: storage!.access_key_id, use_ssl: storage!.use_ssl,
    };
    if (storageSecret) b.secret_access_key = storageSecret;
    return JSON.stringify(b);
  };
  const saveStorage = async () => {
    if (!workspace || !storage) return;
    setStorageBusy(true); setStorageMsg(null);
    try {
      const res = await apiFetch<{ configured: boolean; has_secret: boolean }>(`/workspaces/${workspace.slug}/storage`, { method: 'PATCH', body: storageBody() });
      setStorage({ ...storage, configured: res.configured, has_secret: res.has_secret });
      setStorageSecret('');
      setStorageMsg({ ok: true, text: res.configured ? 'Saved — new artifacts now use your bucket.' : 'Saved — using shared storage.' });
    } catch (e: any) { setStorageMsg({ ok: false, text: e.message || 'Save failed' }); }
    finally { setStorageBusy(false); }
  };
  const testStorage = async () => {
    if (!workspace || !storage) return;
    setStorageBusy(true); setStorageMsg(null);
    try {
      const res = await apiFetch<{ ok: boolean; detail: string }>(`/workspaces/${workspace.slug}/storage/test`, { method: 'POST', body: storageBody() });
      setStorageMsg({ ok: res.ok, text: res.detail });
    } catch (e: any) { setStorageMsg({ ok: false, text: e.message || 'Test failed' }); }
    finally { setStorageBusy(false); }
  };

  // Load saved GitHub token and imported repos
  useEffect(() => {
    const saved = localStorage.getItem('githubToken');
    const savedUser = localStorage.getItem('githubUsername');
    if (saved && savedUser) {
      setGithubToken(saved);
      setGithubUsername(savedUser);
      setGithubConnected(true);
    }
    let savedRepos: any[] = [];
    try {
      const parsed = JSON.parse(localStorage.getItem('githubRepos') || '[]');
      if (Array.isArray(parsed)) savedRepos = parsed;
    } catch {
      /* corrupted value — treat as empty */
    }
    setImportedRepos(new Set(savedRepos.map((r: any) => r.full_name)));
  }, []);

  // Fetch the current user's workspace from our API
  useEffect(() => {
    apiFetch<{ workspaces: Workspace[] }>('/workspaces')
      .then((data) => {
        if (data.workspaces?.length > 0) {
          setWorkspace(data.workspaces[0]);
        }
      })
      .catch(() => {});
  }, []);

  // Fetch repos from our API
  useEffect(() => {
    apiFetch<{ repositories: Repository[] }>('/repos')
      .then((data) => {
        if (data.repositories?.length > 0) {
          setRepos(data.repositories.map((r: any) => ({
            ...r,
            github_owner: r.github_owner || null,
            github_repo: r.github_repo || null,
            github_url: r.github_url || null,
            github_default_branch: r.github_default_branch || null,
          })));
          // Track which GitHub repos are already imported
          const imported = new Set<string>();
          data.repositories.forEach((r: any) => {
            if (r.github_owner && r.github_repo) {
              imported.add(`${r.github_owner}/${r.github_repo}`);
            }
          });
          setImportedRepos(imported);
        }
      })
      .catch(() => {});
  }, []);

  // Load Slack settings from workspace
  useEffect(() => {
    if (!workspace) return;
    apiFetch<{ webhook_url: string; channel: string; enabled: boolean }>(`/workspaces/${workspace.slug}/slack`)
      .then((data) => {
        if (data) {
          setSlackWebhook(data.webhook_url || '');
          setSlackChannel(data.channel || '');
          setSlackEnabled(data.enabled ?? true);
        }
      })
      .catch(() => {});
  }, [workspace?.slug]);

  // Connect to GitHub
  const handleConnect = async () => {
    if (!githubToken.trim()) return;
    setConnecting(true);
    setConnectError('');
    try {
      const res = await fetch('https://api.github.com/user', {
        headers: { Authorization: `Bearer ${githubToken.trim()}` },
      });
      if (!res.ok) {
        setConnectError('Invalid token. Make sure it has repo access.');
        return;
      }
      const user = await res.json();
      setGithubUsername(user.login);
      setGithubConnected(true);
      localStorage.setItem('githubToken', githubToken.trim());
      localStorage.setItem('githubUsername', user.login);
      setShowConnectDialog(false);
    } catch {
      setConnectError('Failed to connect. Check your token and try again.');
    } finally {
      setConnecting(false);
    }
  };

  const handleDisconnect = () => {
    setGithubConnected(false);
    setGithubToken('');
    setGithubUsername('');
    localStorage.removeItem('githubToken');
    localStorage.removeItem('githubUsername');
  };

  // Fetch GitHub repos
  const fetchGithubRepos = async () => {
    setShowImportDialog(true);
    setLoadingGithubRepos(true);
    setRepoSearch('');
    try {
      const token = localStorage.getItem('githubToken');
      const res = await fetch('https://api.github.com/user/repos?per_page=100&sort=updated', {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setGithubRepos(data);
      }
    } catch {
      setGithubRepos([]);
    } finally {
      setLoadingGithubRepos(false);
    }
  };

  // Save a GitHub repo reference locally (no project creation)
  const handleImportRepo = (ghRepo: GitHubRepo) => {
    setImportingRepoId(ghRepo.id);
    try {
      // Save to localStorage as a lightweight reference
      const saved = JSON.parse(localStorage.getItem('githubRepos') || '[]');
      if (!saved.some((r: any) => r.full_name === ghRepo.full_name)) {
        saved.push({
          id: ghRepo.id,
          full_name: ghRepo.full_name,
          name: ghRepo.name,
          description: ghRepo.description,
          private: ghRepo.private,
          html_url: ghRepo.html_url,
          default_branch: ghRepo.default_branch,
          language: ghRepo.language,
        });
        localStorage.setItem('githubRepos', JSON.stringify(saved));
      }
      setImportedRepos((prev) => new Set(prev).add(ghRepo.full_name));
    } finally {
      setImportingRepoId(null);
    }
  };

  // Link existing repo to GitHub
  const handleLink = () => {
    if (!linkingRepo || !githubOwner.trim() || !githubRepo.trim()) return;
    const ghUrl = `https://github.com/${githubOwner.trim()}/${githubRepo.trim()}`;
    setRepos((prev) =>
      prev.map((r) =>
        r.id === linkingRepo.id
          ? { ...r, github_owner: githubOwner.trim(), github_repo: githubRepo.trim(), github_url: ghUrl, github_default_branch: 'main' }
          : r
      )
    );
    const repoOwner = linkingRepo.owner?.username;
    if (repoOwner) {
      apiFetch(`/repos/${repoOwner}/${linkingRepo.name}`, {
        method: 'PATCH',
        body: JSON.stringify({ github_owner: githubOwner.trim(), github_repo: githubRepo.trim(), github_url: ghUrl }),
      }).catch(() => {});
    }
    setShowLinkDialog(false);
    setLinkingRepo(null);
    setGithubOwner('');
    setGithubRepo('');
  };

  const handleUnlink = (repoId: string) => {
    setRepos((prev) =>
      prev.map((r) =>
        r.id === repoId
          ? { ...r, github_owner: null, github_repo: null, github_url: null, github_default_branch: null }
          : r
      )
    );
  };

  // Save Slack settings
  const handleSaveSlack = async () => {
    if (!workspace) return;
    setSlackSaving(true);
    setSlackSaved(false);
    try {
      await apiFetch(`/workspaces/${workspace.slug}/slack`, {
        method: 'PATCH',
        body: JSON.stringify({
          webhook_url: slackWebhook,
          channel: slackChannel,
          enabled: slackEnabled,
        }),
      });
      setSlackSaved(true);
      setTimeout(() => setSlackSaved(false), 3000);
    } catch {
      // ignore
    } finally {
      setSlackSaving(false);
    }
  };

  // Test Slack connection
  const handleTestSlack = async () => {
    if (!workspace) return;
    setSlackTesting(true);
    setSlackTestSent(false);
    setSlackTestError('');
    try {
      await apiFetch(`/workspaces/${workspace.slug}/slack/test`, { method: 'POST' });
      setSlackTestSent(true);
      setTimeout(() => setSlackTestSent(false), 4000);
    } catch (err: any) {
      setSlackTestError(err.message || 'Failed to send test notification');
      setTimeout(() => setSlackTestError(''), 4000);
    } finally {
      setSlackTesting(false);
    }
  };

  const linkedCount = repos.filter((r) => r.github_url).length;
  const filteredGithubRepos = githubRepos.filter((r) =>
    !repoSearch || r.full_name.toLowerCase().includes(repoSearch.toLowerCase()) || r.description?.toLowerCase().includes(repoSearch.toLowerCase())
  );

  return (
    <div className="container mx-auto px-4 py-8 space-y-8">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <Settings className="h-6 w-6" />
          Settings
        </h1>
        <p className="text-muted-foreground mt-1">Manage your workspace and integrations</p>
      </div>

      {/* Workspace */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2"><Building2 className="h-5 w-5" /> Workspace</CardTitle>
          <CardDescription>Your organization workspace settings</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="text-sm font-medium">Workspace Name</label>
              <Input value={workspace?.name ?? ''} onChange={(e) => workspace && setWorkspace({ ...workspace, name: e.target.value })} disabled={!workspace} className="mt-1" />
            </div>
            <div>
              <label className="text-sm font-medium">Slug</label>
              <Input value={workspace?.slug ?? ''} disabled className="mt-1 bg-muted" />
            </div>
          </div>
          <div>
            <label className="text-sm font-medium">Description</label>
            <Input value={workspace?.description ?? ''} onChange={(e) => workspace && setWorkspace({ ...workspace, description: e.target.value })} disabled={!workspace} className="mt-1" />
          </div>
          <Button size="sm" disabled={!workspace} onClick={async () => {
            if (!workspace) return;
            try { await apiFetch(`/workspaces/${workspace.slug}`, { method: 'PATCH', body: JSON.stringify({ name: workspace.name, description: workspace.description }) }); } catch {}
          }}>Save Changes</Button>
        </CardContent>
      </Card>

      {/* Agent Access / API Key */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2"><Key className="h-5 w-5" /> Agent Access</CardTitle>
          <CardDescription>
            A personal API key for agents and the MCP server. Send it as the{' '}
            <code className="text-xs bg-muted px-1 py-0.5 rounded">X-API-Key</code> header, or set it as{' '}
            <code className="text-xs bg-muted px-1 py-0.5 rounded">GPM_API_KEY</code> for the MCP server.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {generatedKey ? (
            <div className="space-y-2">
              <div className="flex items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-200">
                <AlertCircle className="h-4 w-4 shrink-0" />
                Copy this key now — you won&apos;t be able to see it again.
              </div>
              <div className="flex items-center gap-2">
                <Input
                  readOnly
                  value={generatedKey}
                  className="font-mono text-xs"
                  onFocus={(e) => e.currentTarget.select()}
                />
                <Button variant="outline" size="sm" onClick={copyKey}>
                  {keyCopied ? <><Check className="h-4 w-4 mr-1" /> Copied</> : <><Copy className="h-4 w-4 mr-1" /> Copy</>}
                </Button>
              </div>
            </div>
          ) : apiKeyStatus?.has_key ? (
            <div className="flex items-center gap-2 text-sm">
              <Badge variant="outline" className="gap-1 text-green-600"><CheckCircle className="h-3 w-3" /> Key active</Badge>
              <code className="text-xs text-muted-foreground">{apiKeyStatus.hint}</code>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">
              No agent key yet. Generate one to connect agents or the MCP server.
            </p>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" onClick={generateApiKey} disabled={keyBusy}>
              {keyBusy ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <Key className="h-4 w-4 mr-1" />}
              {apiKeyStatus?.has_key ? 'Regenerate key' : 'Generate key'}
            </Button>
            {apiKeyStatus?.has_key && (
              <Button size="sm" variant="outline" className="text-red-600" onClick={revokeApiKey} disabled={keyBusy}>
                Revoke
              </Button>
            )}
          </div>

          <p className="text-xs text-muted-foreground">
            Regenerating replaces the previous key (anything using the old one stops working). Hosted MCP endpoint:{' '}
            <code className="text-xs bg-muted px-1 py-0.5 rounded">https://mcp-production-7a10.up.railway.app/mcp</code>
          </p>
        </CardContent>
      </Card>

      {/* Object Storage (BYO S3) — owner only */}
      {storageCanManage && storage && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2"><Database className="h-5 w-5" /> Object Storage</CardTitle>
            <CardDescription>
              Bring your own S3-compatible bucket for this workspace&apos;s uploaded artifacts.
              Leave blank to use the platform&apos;s shared storage.{' '}
              {storage.configured
                ? `Currently using your bucket "${storage.bucket}".`
                : 'Currently using shared storage.'}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <label className="text-sm font-medium">Endpoint URL</label>
                <Input value={storage.endpoint_url} onChange={(e) => setStorage({ ...storage, endpoint_url: e.target.value })}
                  placeholder="https://s3.amazonaws.com" className="mt-1" />
              </div>
              <div>
                <label className="text-sm font-medium">Bucket</label>
                <Input value={storage.bucket} onChange={(e) => setStorage({ ...storage, bucket: e.target.value })}
                  placeholder="my-artifacts" className="mt-1" />
              </div>
              <div>
                <label className="text-sm font-medium">Region</label>
                <Input value={storage.region} onChange={(e) => setStorage({ ...storage, region: e.target.value })}
                  placeholder="us-east-1" className="mt-1" />
              </div>
              <div>
                <label className="text-sm font-medium">Access Key ID</label>
                <Input value={storage.access_key_id} onChange={(e) => setStorage({ ...storage, access_key_id: e.target.value })} className="mt-1" />
              </div>
              <div>
                <label className="text-sm font-medium">Secret Access Key</label>
                <Input type="password" value={storageSecret} onChange={(e) => setStorageSecret(e.target.value)}
                  placeholder={storage.has_secret ? '•••••••• (unchanged)' : 'secret key'} className="mt-1" />
              </div>
              <div className="flex items-center gap-2 mt-6">
                <input id="s3ssl" type="checkbox" checked={storage.use_ssl}
                  onChange={(e) => setStorage({ ...storage, use_ssl: e.target.checked })} className="rounded" />
                <label htmlFor="s3ssl" className="text-sm">Use TLS (https)</label>
              </div>
            </div>

            {storageMsg && (
              <div className={`text-sm rounded-md px-3 py-2 ${storageMsg.ok
                ? 'bg-green-50 text-green-700 dark:bg-green-950 dark:text-green-300'
                : 'bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300'}`}>
                {storageMsg.text}
              </div>
            )}

            <div className="flex gap-2">
              <Button size="sm" onClick={saveStorage} disabled={storageBusy}>
                {storageBusy && <Loader2 className="h-4 w-4 mr-1 animate-spin" />} Save
              </Button>
              <Button size="sm" variant="outline" onClick={testStorage} disabled={storageBusy}>Test connection</Button>
            </div>

            <p className="text-xs text-muted-foreground">
              Changing the bucket affects <strong>new</strong> uploads only — files already stored in the previous
              bucket remain there. The secret key is encrypted at rest and never shown again.
            </p>
          </CardContent>
        </Card>
      )}

      {/* Slack app install — "Add to Slack" (the bot that reads each client's channel) */}
      {slackApp && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2"><Database className="h-5 w-5" /> Slack</CardTitle>
            <CardDescription>
              Install the support bot into your Slack workspace, then map one channel to each client
              (Support → a customer → Slack channel). The bot reads those channels and files tickets.
              {slackApp.connected
                ? ` Connected to ${slackApp.team_name || 'your Slack'}.`
                : (slackApp.configured ? ' Not connected yet.' : ' Slack app not configured on the server (set SLACK_CLIENT_ID / SLACK_CLIENT_SECRET).')}
            </CardDescription>
          </CardHeader>
          <CardContent className="flex items-center gap-2">
            {slackApp.connected ? (
              <Button size="sm" variant="outline" onClick={disconnectSlack}>Disconnect Slack</Button>
            ) : (
              <Button size="sm" disabled={!slackApp.authorize_url}
                onClick={() => { if (slackApp.authorize_url) window.location.href = slackApp.authorize_url; }}>
                Add to Slack
              </Button>
            )}
          </CardContent>
        </Card>
      )}

      {/* KnowledgeHub (Onyx) — one project per workspace, named after it */}
      {onyx && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2"><Database className="h-5 w-5" /> KnowledgeHub</CardTitle>
            <CardDescription>
              This workspace&apos;s documents &amp; specs are indexed into a dedicated Onyx project
              named <strong>{onyx.project}</strong>{onyx.auto_index ? ', kept in sync on every edit.' : '.'}{' '}
              {onyx.enabled ? '' : 'Set ONYX_API_KEY on the API to enable.'}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {onyxMsg && (
              <div className={`text-sm rounded-md px-3 py-2 ${onyxMsg.ok
                ? 'bg-green-50 text-green-700 dark:bg-green-950 dark:text-green-300'
                : 'bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300'}`}>
                {onyxMsg.text}
              </div>
            )}
            <div className="flex items-center gap-2">
              <Button size="sm" onClick={reindexOnyx} disabled={onyxBusy || !onyx.enabled}>
                {onyxBusy && <Loader2 className="h-4 w-4 mr-1 animate-spin" />} Reindex now
              </Button>
              <span className="text-xs text-muted-foreground">
                Ensures the project exists and re-indexes all documents in this workspace.
              </span>
            </div>
          </CardContent>
        </Card>
      )}

      {/* GitHub Account Connection */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <div>
              <CardTitle className="flex items-center gap-2"><Github className="h-5 w-5" /> GitHub Account</CardTitle>
              <CardDescription>Connect your GitHub account to import repositories and track pull requests.</CardDescription>
            </div>
            {githubConnected ? (
              <Badge className="bg-green-100 text-green-700 border-green-200">
                <CheckCircle className="h-3 w-3 mr-1" /> Connected
              </Badge>
            ) : (
              <Badge variant="secondary">Not connected</Badge>
            )}
          </div>
        </CardHeader>
        <CardContent>
          {githubConnected ? (
            <div className="space-y-4">
              <div className="flex items-center justify-between p-4 border rounded-lg bg-muted/30">
                <div className="flex items-center gap-3">
                  <div className="h-10 w-10 rounded-full bg-gray-800 flex items-center justify-center">
                    <Github className="h-5 w-5 text-white" />
                  </div>
                  <div>
                    <p className="font-medium">{githubUsername}</p>
                    <p className="text-xs text-muted-foreground">github.com/{githubUsername}</p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <Button variant="outline" size="sm" onClick={fetchGithubRepos}>
                    <Download className="h-4 w-4 mr-1" />
                    Import Repos
                  </Button>
                  <Button variant="ghost" size="sm" className="text-red-500 hover:text-red-600" onClick={handleDisconnect}>
                    Disconnect
                  </Button>
                </div>
              </div>

              <p className="text-xs text-muted-foreground">
                Your GitHub personal access token is stored locally in your browser. It's used to list your repositories and is never sent to our servers.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              <p className="text-sm text-muted-foreground">
                Connect your GitHub account to import repositories as projects. You'll need a Personal Access Token with <code className="bg-muted px-1 py-0.5 rounded text-xs">repo</code> scope.
              </p>
              <Button onClick={() => setShowConnectDialog(true)}>
                <Github className="h-4 w-4 mr-2" />
                Connect GitHub Account
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Linked Repositories */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <div>
              <CardTitle className="flex items-center gap-2"><FolderOpen className="h-5 w-5" /> Projects</CardTitle>
              <CardDescription>Your projects and their GitHub repository links.</CardDescription>
            </div>
            <Badge variant="secondary">{linkedCount}/{repos.length} linked</Badge>
          </div>
        </CardHeader>
        <CardContent>
          <div className="space-y-3">
            {repos.map((repo) => (
              <div key={repo.id} className="flex items-center justify-between p-4 border rounded-lg hover:bg-muted/30 transition-colors">
                <div className="flex items-center gap-3">
                  <FolderOpen className="h-5 w-5 text-muted-foreground" />
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{repo.name}</span>
                      <Badge variant={repo.visibility === 'public' ? 'default' : 'secondary'} className="text-xs">
                        {repo.visibility === 'public' ? <Globe className="h-3 w-3 mr-1" /> : <Lock className="h-3 w-3 mr-1" />}
                        {repo.visibility}
                      </Badge>
                    </div>
                    {repo.description && <p className="text-xs text-muted-foreground mt-0.5">{repo.description}</p>}
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  {repo.github_url ? (
                    <>
                      <div className="flex items-center gap-2 text-sm">
                        <CheckCircle className="h-4 w-4 text-green-500" />
                        <a href={repo.github_url} target="_blank" rel="noopener noreferrer" className="flex items-center gap-1 text-primary hover:underline">
                          <Github className="h-3.5 w-3.5" />
                          {repo.github_owner}/{repo.github_repo}
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      </div>
                      <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => handleUnlink(repo.id)}>
                        <Unlink className="h-4 w-4" />
                      </Button>
                    </>
                  ) : (
                    <Button variant="outline" size="sm" onClick={() => {
                      setLinkingRepo(repo);
                      setGithubOwner('');
                      setGithubRepo(repo.name);
                      setShowLinkDialog(true);
                    }}>
                      <Link2 className="h-4 w-4 mr-1" />
                      Link to GitHub
                    </Button>
                  )}
                </div>
              </div>
            ))}
            {repos.length === 0 && (
              <div className="py-8 text-center text-muted-foreground">
                <FolderOpen className="h-8 w-8 mx-auto mb-2" />
                <p>No projects yet. {githubConnected ? 'Import repos from GitHub above.' : 'Connect GitHub to import repos.'}</p>
              </div>
            )}
          </div>
        </CardContent>
      </Card>

      {/* Slack Integration */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <div>
              <CardTitle className="flex items-center gap-2">
                <MessageSquare className="h-5 w-5" />
                Slack Notifications
              </CardTitle>
              <CardDescription>
                Get notified in Slack when issues are assigned, reviews requested, and more.
              </CardDescription>
            </div>
            <Badge variant={slackWebhook ? 'default' : 'secondary'} className={slackWebhook ? 'bg-green-100 text-green-700 border-green-200' : ''}>
              {slackWebhook ? <CheckCircle className="h-3 w-3 mr-1" /> : null}
              {slackWebhook ? 'Configured' : 'Not configured'}
            </Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-6">
          {/* Webhook URL */}
          <div className="space-y-1">
            <label className="text-sm font-medium">Webhook URL</label>
            <Input
              type="url"
              placeholder="https://hooks.slack.com/services/T.../B.../..."
              value={slackWebhook}
              onChange={(e) => setSlackWebhook(e.target.value)}
            />
            <p className="text-xs text-muted-foreground">
              Create an incoming webhook at{' '}
              <a href="https://api.slack.com/messaging/webhooks" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">
                api.slack.com/messaging/webhooks
              </a>
            </p>
          </div>

          {/* Channel */}
          <div className="space-y-1">
            <label className="text-sm font-medium">Channel (optional)</label>
            <Input
              placeholder="#general"
              value={slackChannel}
              onChange={(e) => setSlackChannel(e.target.value)}
            />
            <p className="text-xs text-muted-foreground">
              Override the default channel set in the webhook. Leave blank to use the webhook default.
            </p>
          </div>

          {/* Enable/Disable */}
          <div className="flex items-center justify-between p-4 border rounded-lg">
            <div>
              <p className="text-sm font-medium">Enable notifications</p>
              <p className="text-xs text-muted-foreground">Send Slack messages when events occur</p>
            </div>
            <button
              className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${slackEnabled ? 'bg-primary' : 'bg-gray-300'}`}
              onClick={() => setSlackEnabled(!slackEnabled)}
              type="button"
            >
              <span
                className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${slackEnabled ? 'translate-x-6' : 'translate-x-1'}`}
              />
            </button>
          </div>

          {/* Events list */}
          <div>
            <p className="text-sm font-medium mb-3">Events that trigger notifications</p>
            <div className="space-y-2">
              <div className="flex items-center gap-3 text-sm text-muted-foreground">
                <UserPlus className="h-4 w-4 text-blue-500" />
                <span>Issue assigned to someone</span>
              </div>
              <div className="flex items-center gap-3 text-sm text-muted-foreground">
                <FilePlus className="h-4 w-4 text-green-500" />
                <span>Issue created</span>
              </div>
              <div className="flex items-center gap-3 text-sm text-muted-foreground">
                <FileText className="h-4 w-4 text-purple-500" />
                <span>Review requested on document</span>
              </div>
              <div className="flex items-center gap-3 text-sm text-muted-foreground">
                <Lock className="h-4 w-4 text-orange-500" />
                <span>Document locked</span>
              </div>
              <div className="flex items-center gap-3 text-sm text-muted-foreground">
                <Rocket className="h-4 w-4 text-indigo-500" />
                <span>Release shipped</span>
              </div>
            </div>
          </div>

          {/* Actions */}
          <div className="flex items-center gap-3">
            <Button size="sm" onClick={handleSaveSlack} disabled={slackSaving}>
              {slackSaving ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              {slackSaved ? (
                <><Check className="h-4 w-4 mr-2" /> Saved</>
              ) : (
                'Save Slack Settings'
              )}
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={handleTestSlack}
              disabled={!slackWebhook || slackTesting}
            >
              {slackTesting ? (
                <Loader2 className="h-4 w-4 mr-2 animate-spin" />
              ) : (
                <Send className="h-4 w-4 mr-2" />
              )}
              {slackTestSent ? 'Sent!' : 'Send Test'}
            </Button>
            {slackTestError && (
              <span className="text-xs text-red-500 flex items-center gap-1">
                <AlertCircle className="h-3 w-3" />
                {slackTestError}
              </span>
            )}
          </div>
        </CardContent>
      </Card>

      {/* Connect GitHub Dialog */}
      <Dialog open={showConnectDialog} onOpenChange={setShowConnectDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2"><Github className="h-5 w-5" /> Connect GitHub</DialogTitle>
            <DialogDescription>
              Enter a GitHub Personal Access Token to connect your account.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-1">
              <label className="text-sm font-medium">Personal Access Token</label>
              <Input
                type="password"
                placeholder="ghp_xxxxxxxxxxxxxxxxxxxx"
                value={githubToken}
                onChange={(e) => setGithubToken(e.target.value)}
              />
              <p className="text-xs text-muted-foreground">
                Create a token at{' '}
                <a href="https://github.com/settings/tokens/new" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">
                  github.com/settings/tokens
                </a>
                {' '}with <code className="bg-muted px-1 py-0.5 rounded">repo</code> scope.
              </p>
            </div>
            {connectError && (
              <div className="flex items-center gap-2 text-sm text-red-600 bg-red-50 p-2 rounded">
                <AlertCircle className="h-4 w-4 flex-shrink-0" />
                {connectError}
              </div>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowConnectDialog(false)}>Cancel</Button>
            <Button onClick={handleConnect} disabled={!githubToken.trim() || connecting}>
              {connecting ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Github className="h-4 w-4 mr-2" />}
              Connect
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Import GitHub Repos Dialog */}
      <Dialog open={showImportDialog} onOpenChange={setShowImportDialog}>
        <DialogContent className="max-w-2xl max-h-[80vh] flex flex-col">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2"><Download className="h-5 w-5" /> Import GitHub Repositories</DialogTitle>
            <DialogDescription>
              Select repositories to import as projects. Each imported repo will be linked to its GitHub source.
            </DialogDescription>
          </DialogHeader>

          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input placeholder="Search repositories..." value={repoSearch} onChange={(e) => setRepoSearch(e.target.value)} className="pl-9" />
          </div>

          <div className="flex-1 overflow-y-auto space-y-1 min-h-0" style={{ maxHeight: '50vh' }}>
            {loadingGithubRepos && (
              <div className="py-8 text-center">
                <Loader2 className="h-6 w-6 animate-spin mx-auto text-muted-foreground" />
                <p className="text-sm text-muted-foreground mt-2">Loading repositories from GitHub...</p>
              </div>
            )}
            {!loadingGithubRepos && filteredGithubRepos.map((ghRepo) => {
              const alreadyImported = importedRepos.has(ghRepo.full_name);
              return (
                <div key={ghRepo.id} className="flex items-center justify-between p-3 rounded-lg border hover:bg-muted/30 transition-colors">
                  <div className="flex items-center gap-3 min-w-0 flex-1">
                    <Github className="h-4 w-4 text-muted-foreground flex-shrink-0" />
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-medium truncate">{ghRepo.full_name}</span>
                        <Badge variant={ghRepo.private ? 'secondary' : 'outline'} className="text-[10px] flex-shrink-0">
                          {ghRepo.private ? <Lock className="h-2.5 w-2.5 mr-0.5" /> : <Globe className="h-2.5 w-2.5 mr-0.5" />}
                          {ghRepo.private ? 'Private' : 'Public'}
                        </Badge>
                        {ghRepo.language && (
                          <Badge variant="outline" className="text-[10px] flex-shrink-0">{ghRepo.language}</Badge>
                        )}
                      </div>
                      {ghRepo.description && (
                        <p className="text-xs text-muted-foreground truncate mt-0.5">{ghRepo.description}</p>
                      )}
                    </div>
                  </div>
                  <div className="flex-shrink-0 ml-3">
                    {alreadyImported ? (
                      <Badge className="bg-green-100 text-green-700 text-xs">
                        <Check className="h-3 w-3 mr-1" /> Imported
                      </Badge>
                    ) : (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={importingRepoId === ghRepo.id}
                        onClick={() => handleImportRepo(ghRepo)}
                      >
                        {importingRepoId === ghRepo.id ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <>
                            <Download className="h-3 w-3 mr-1" />
                            Import
                          </>
                        )}
                      </Button>
                    )}
                  </div>
                </div>
              );
            })}
            {!loadingGithubRepos && filteredGithubRepos.length === 0 && (
              <div className="py-8 text-center text-sm text-muted-foreground">
                {repoSearch ? 'No repositories match your search.' : 'No repositories found.'}
              </div>
            )}
          </div>

          <DialogFooter>
            <Button variant="outline" onClick={() => setShowImportDialog(false)}>Done</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Link to GitHub Dialog */}
      <Dialog open={showLinkDialog} onOpenChange={(open) => { if (!open) setShowLinkDialog(false); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2"><Github className="h-5 w-5" /> Link to GitHub Repository</DialogTitle>
            <DialogDescription>Connect "{linkingRepo?.name}" to a GitHub repository.</DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-1">
              <label className="text-sm font-medium">GitHub Owner / Organization</label>
              <Input placeholder="e.g. acme-corp" value={githubOwner} onChange={(e) => setGithubOwner(e.target.value)} />
            </div>
            <div className="space-y-1">
              <label className="text-sm font-medium">GitHub Repository Name</label>
              <Input placeholder="e.g. web-app" value={githubRepo} onChange={(e) => setGithubRepo(e.target.value)} />
            </div>
            {githubOwner && githubRepo && (
              <div className="p-3 bg-muted rounded-lg text-sm">
                <span className="text-muted-foreground">Will link to: </span>
                <span className="font-mono text-primary">github.com/{githubOwner}/{githubRepo}</span>
              </div>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowLinkDialog(false)}>Cancel</Button>
            <Button onClick={handleLink} disabled={!githubOwner.trim() || !githubRepo.trim()}>
              <Link2 className="h-4 w-4 mr-2" /> Link Repository
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}