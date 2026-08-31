'use client';

import { useState, useEffect } from 'react';
import { useParams } from 'next/navigation';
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
  Network,
  User,
  Users,
  ShieldCheck,
  Bot,
  Plug,
  Cpu,
  Compass,
  Sun,
  Moon,
  Monitor,
} from 'lucide-react';
import Link from 'next/link';
import { useTheme } from 'next-themes';
import { usePalette, PALETTES } from '@/components/theme/palette-provider';
import { cn } from '@/lib/utils';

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
  workspace_id?: string | null;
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
  // Workspace-scoped route: lock settings to the URL's [slug] (bare /settings has no slug).
  const routeSlug = useParams<{ slug?: string }>()?.slug;
  const [repos, setRepos] = useState<Repository[]>([]);
  const [showLinkDialog, setShowLinkDialog] = useState(false);
  const [linkingRepo, setLinkingRepo] = useState<Repository | null>(null);
  const [githubOwner, setGithubOwner] = useState('');
  const [githubRepo, setGithubRepo] = useState('');

  // GitHub App connection state (tokenless; details live in githubApp/ghCreds below)
  const [githubConnected, setGithubConnected] = useState(false);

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

  // Knowledge graph reindex + glossary quality moved to the workspace Glossary page (atlas #629).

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

  // GitHub App install (tokenless) — owner only. The workspace installs OUR (or its own
  // configured) GitHub App; the backend mints installation tokens server-side.
  interface GitHubAppCfg { configured: boolean; connected: boolean; account_login?: string | null; account_type?: string | null; install_url?: string | null; oauth_configured?: boolean; oauth_connected?: boolean; oauth_login?: string | null; oauth_authorize_url?: string | null }
  interface GitHubCredsStatus { app_id?: string | null; app_slug?: string | null; client_id?: string | null; has_client_secret: boolean; has_private_key: boolean; has_webhook_secret: boolean; using_workspace_config: boolean }
  const [githubApp, setGithubApp] = useState<GitHubAppCfg | null>(null);
  const [ghCreds, setGhCreds] = useState<GitHubCredsStatus | null>(null);
  const [showGhCreds, setShowGhCreds] = useState(false);
  const [ghForm, setGhForm] = useState({ app_id: '', app_slug: '', client_id: '', client_secret: '', private_key: '', webhook_secret: '' });
  const [ghSaving, setGhSaving] = useState(false);

  const loadGithubApp = () => {
    if (!workspace?.slug) return;
    apiFetch<GitHubAppCfg>(`/workspaces/${workspace.slug}/github`)
      .then((g) => { setGithubApp(g); setGithubConnected(!!g.connected || !!g.oauth_connected); })
      .catch(() => setGithubApp(null));
    apiFetch<GitHubCredsStatus>(`/workspaces/${workspace.slug}/github/credentials`)
      .then(setGhCreds).catch(() => setGhCreds(null));
  };
  useEffect(loadGithubApp, [workspace?.slug]);

  const saveGhCreds = async () => {
    if (!workspace) return;
    setGhSaving(true);
    try {
      // Send only non-empty fields; empty string would clear a saved value.
      const body: any = {};
      for (const [k, v] of Object.entries(ghForm)) if (v.trim()) body[k] = v.trim();
      await apiFetch(`/workspaces/${workspace.slug}/github/credentials`, { method: 'PUT', body: JSON.stringify(body) });
      setGhForm({ app_id: '', app_slug: '', client_id: '', client_secret: '', private_key: '', webhook_secret: '' });
      setShowGhCreds(false);
      loadGithubApp();
    } catch { /* surfaced via reload */ }
    finally { setGhSaving(false); }
  };

  const disconnectGithubApp = async () => {
    if (!workspace) return;
    try {
      await apiFetch(`/workspaces/${workspace.slug}/github`, { method: 'DELETE' });
      loadGithubApp();
    } catch { /* ignore */ }
  };

  // OAuth ("Connect with GitHub") — the simpler, user-scoped alternative to installing.
  const connectGithubOauth = () => {
    if (githubApp?.oauth_authorize_url) window.location.href = githubApp.oauth_authorize_url;
  };
  const disconnectGithubOauth = async () => {
    if (!workspace) return;
    try {
      await apiFetch(`/workspaces/${workspace.slug}/github/oauth`, { method: 'DELETE' });
      loadGithubApp();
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

  // Resolve which workspace to configure: on /workspaces/[slug]/settings lock to the route's
  // workspace; on the bare /settings route fall back to the remembered choice, else the first.
  useEffect(() => {
    apiFetch<{ workspaces: Workspace[] }>('/workspaces')
      .then((data) => {
        const list = data.workspaces ?? [];
        if (list.length === 0) return;
        let savedSlug: string | null = null;
        try { savedSlug = localStorage.getItem('settings.workspaceSlug'); } catch {}
        setWorkspace(
          list.find((w) => w.slug === routeSlug)
          ?? list.find((w) => w.slug === savedSlug)
          ?? list[0],
        );
      })
      .catch(() => {});
  }, [routeSlug]);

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

  // Install the GitHub App (tokenless): send the owner to GitHub's install portal.
  const installGithubApp = () => {
    if (githubApp?.install_url) window.location.href = githubApp.install_url;
  };

  // Fetch the repos the installation can see (server-side, tokenless).
  const fetchGithubRepos = async () => {
    if (!workspace) return;
    setShowImportDialog(true);
    setLoadingGithubRepos(true);
    setRepoSearch('');
    try {
      const data = await apiFetch<any[]>(`/workspaces/${workspace.slug}/github/repos`);
      // Map the backend GitHubRepo shape onto the dialog's expected fields.
      setGithubRepos((data || []).map((r) => ({
        id: r.id, full_name: r.full_name, name: r.name, description: r.description ?? null,
        private: r.private, html_url: r.html_url, default_branch: r.default_branch || 'main',
        language: r.language ?? null, stargazers_count: 0, updated_at: '',
      })));
    } catch {
      setGithubRepos([]);
    } finally {
      setLoadingGithubRepos(false);
    }
  };

  // "Import" a GitHub repo == link it to a backend repository of the same name (if one
  // exists), persisting github_owner/github_repo so issues can attach PRs/branches.
  const handleImportRepo = async (ghRepo: GitHubRepo) => {
    setImportingRepoId(ghRepo.id);
    try {
      const [ghOwner, ghName] = ghRepo.full_name.split('/');
      const target = repos.find((r) => r.name === ghName);
      if (target?.owner?.username) {
        await apiFetch(`/repos/${target.owner.username}/${target.name}`, {
          method: 'PATCH',
          body: JSON.stringify({ github_owner: ghOwner, github_repo: ghName, github_url: ghRepo.html_url }),
        });
        setRepos((prev) => prev.map((r) => r.id === target.id
          ? { ...r, github_owner: ghOwner, github_repo: ghName, github_url: ghRepo.html_url, github_default_branch: ghRepo.default_branch }
          : r));
      }
      setImportedRepos((prev) => new Set(prev).add(ghRepo.full_name));
    } catch {
      /* leave UI unchanged on failure */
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
    <div className="flex h-full flex-col bg-card">
      <div className="shrink-0 border-b border-border px-7 pb-5 pt-7">
        <div className="text-[20px] font-semibold tracking-tight">Settings</div>
        <p className="mt-1 text-[13px] text-muted-foreground">
          Your preferences and everything about {workspace?.name || 'this workspace'}.
        </p>
      </div>
      <div className="flex min-h-0 flex-1">
        <SettingsNav slug={workspace?.slug} />
        <div className="min-w-0 flex-1 overflow-y-auto bg-background px-8 py-8">
          <div className="mx-auto max-w-[720px] space-y-5">
            <PreferencesSection />
            <div className="pt-3 text-[13px] font-semibold uppercase tracking-wide text-muted-foreground">
              {workspace?.name || 'Workspace'}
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

      {/* Knowledge graph + Glossary quality moved to the workspace Glossary nav page (atlas #629). */}

      {/* GitHub App (tokenless install) */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <div>
              <CardTitle className="flex items-center gap-2"><Github className="h-5 w-5" /> GitHub App</CardTitle>
              <CardDescription>Install the GitHub App on your org to list repositories and track pull requests — no personal access token.</CardDescription>
            </div>
            {githubApp?.connected ? (
              <Badge className="bg-green-100 text-green-700 border-green-200">
                <CheckCircle className="h-3 w-3 mr-1" /> Installed
              </Badge>
            ) : (
              <Badge variant="secondary">Not installed</Badge>
            )}
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {githubApp?.connected ? (
            <div className="flex items-center justify-between p-4 border rounded-lg bg-muted/30">
              <div className="flex items-center gap-3">
                <div className="h-10 w-10 rounded-full bg-gray-800 flex items-center justify-center">
                  <Github className="h-5 w-5 text-white" />
                </div>
                <div>
                  <p className="font-medium">{githubApp.account_login || 'Installed'}</p>
                  <p className="text-xs text-muted-foreground">{githubApp.account_type || 'GitHub App installed'}</p>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <Button variant="outline" size="sm" onClick={fetchGithubRepos}>
                  <Download className="h-4 w-4 mr-1" />
                  Link Repos
                </Button>
                {githubApp.install_url && (
                  <Button variant="outline" size="sm" onClick={installGithubApp}>Reconfigure</Button>
                )}
                <Button variant="ghost" size="sm" className="text-red-500 hover:text-red-600" onClick={disconnectGithubApp}>
                  Disconnect
                </Button>
              </div>
            </div>
          ) : githubApp?.oauth_connected ? (
            <div className="flex items-center justify-between p-4 border rounded-lg bg-muted/30">
              <div className="flex items-center gap-3">
                <div className="h-10 w-10 rounded-full bg-gray-800 flex items-center justify-center">
                  <Github className="h-5 w-5 text-white" />
                </div>
                <div>
                  <p className="font-medium">{githubApp.oauth_login || 'Connected'}</p>
                  <p className="text-xs text-muted-foreground">Connected with GitHub (OAuth)</p>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <Button variant="outline" size="sm" onClick={fetchGithubRepos}>
                  <Download className="h-4 w-4 mr-1" />
                  Link Repos
                </Button>
                <Button variant="ghost" size="sm" className="text-red-500 hover:text-red-600" onClick={disconnectGithubOauth}>
                  Disconnect
                </Button>
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              <p className="text-sm text-muted-foreground">
                {(githubApp?.configured || githubApp?.oauth_configured)
                  ? "Connect GitHub to link repositories to issues and track pull requests. You'll be sent to GitHub — no token needed."
                  : "GitHub isn't set up on the server yet. Once an admin configures it, connecting is one click. You can also point this workspace at your own GitHub App under Advanced."}
              </p>
              <div className="flex flex-wrap items-center gap-2">
                {githubApp?.install_url && (
                  <Button onClick={installGithubApp}>
                    <Github className="h-4 w-4 mr-2" />
                    Install GitHub App
                  </Button>
                )}
                {githubApp?.oauth_configured && (
                  <Button variant={githubApp?.install_url ? 'outline' : 'default'} onClick={connectGithubOauth} disabled={!githubApp?.oauth_authorize_url}>
                    <Github className="h-4 w-4 mr-2" />
                    Connect with GitHub
                  </Button>
                )}
                {!githubApp?.install_url && !githubApp?.oauth_configured && (
                  <Button disabled><Github className="h-4 w-4 mr-2" /> Connect GitHub</Button>
                )}
              </div>
              {githubApp?.install_url && githubApp?.oauth_configured && (
                <p className="text-xs text-muted-foreground">
                  <strong>Install GitHub App</strong> (recommended): org-level, pick specific repos, PR auto-sync.
                  {' '}<strong>Connect with GitHub</strong>: quick OAuth using your own account access.
                </p>
              )}
            </div>
          )}

          {/* Advanced: bring-your-own GitHub App (per-workspace credentials). Collapsed by
              default — the common path is the platform App + the Install button above. */}
          {!githubApp?.connected && !githubApp?.oauth_connected && (
            <button type="button" className="text-xs text-muted-foreground hover:text-foreground underline"
              onClick={() => setShowGhCreds((v) => !v)}>
              {showGhCreds ? 'Hide advanced' : 'Advanced: use your own GitHub App'}
            </button>
          )}

          {/* Per-workspace App credentials form (owner-only; secrets write-only) */}
          {showGhCreds && (
            <div className="space-y-2 border rounded-lg p-4 bg-muted/20">
              <p className="text-xs text-muted-foreground">
                {ghCreds?.using_workspace_config ? 'Using this workspace’s own GitHub App.' : 'Falling back to the platform GitHub App (if configured on the server).'}
                {' '}Leave a field blank to keep its current value.
              </p>
              <div className="grid grid-cols-2 gap-2">
                <input className="text-sm border rounded px-2 py-1 bg-background" placeholder={ghCreds?.app_id ? `App ID (set)` : 'App ID'}
                  value={ghForm.app_id} onChange={(e) => setGhForm({ ...ghForm, app_id: e.target.value })} />
                <input className="text-sm border rounded px-2 py-1 bg-background" placeholder={ghCreds?.app_slug ? `App slug (${ghCreds.app_slug})` : 'App slug (github.com/apps/<slug>)'}
                  value={ghForm.app_slug} onChange={(e) => setGhForm({ ...ghForm, app_slug: e.target.value })} />
                <input className="text-sm border rounded px-2 py-1 bg-background" placeholder={ghCreds?.client_id ? `Client ID (set)` : 'Client ID'}
                  value={ghForm.client_id} onChange={(e) => setGhForm({ ...ghForm, client_id: e.target.value })} />
                <input className="text-sm border rounded px-2 py-1 bg-background" type="password" placeholder={ghCreds?.has_client_secret ? 'Client secret (set)' : 'Client secret'}
                  value={ghForm.client_secret} onChange={(e) => setGhForm({ ...ghForm, client_secret: e.target.value })} />
                <input className="text-sm border rounded px-2 py-1 bg-background" type="password" placeholder={ghCreds?.has_webhook_secret ? 'Webhook secret (set)' : 'Webhook secret'}
                  value={ghForm.webhook_secret} onChange={(e) => setGhForm({ ...ghForm, webhook_secret: e.target.value })} />
              </div>
              <textarea className="w-full text-sm border rounded px-2 py-1 bg-background font-mono" rows={3}
                placeholder={ghCreds?.has_private_key ? 'Private key PEM (set — paste to replace)' : 'Private key PEM (-----BEGIN RSA PRIVATE KEY-----)'}
                value={ghForm.private_key} onChange={(e) => setGhForm({ ...ghForm, private_key: e.target.value })} />
              <div className="flex justify-end">
                <Button size="sm" onClick={saveGhCreds} disabled={ghSaving}>
                  {ghSaving ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Save credentials'}
                </Button>
              </div>
            </div>
          )}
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
        </div>
      </div>
    </div>
  );
}

// ── Settings left nav (Personal · Workspace) ──────────────────────────────────
function SettingsNav({ slug }: { slug?: string }) {
  const ws = (p: string) => (slug ? `/workspaces/${slug}/${p}` : '/settings');
  const items = [
    { label: 'General', href: '/settings', Icon: Building2 },
    { label: 'Team', href: ws('team'), Icon: Users },
    { label: 'Roles', href: ws('roles'), Icon: ShieldCheck },
    { label: 'Document types', href: ws('document-templates'), Icon: FileText },
    { label: 'Agents & skills', href: ws('agents'), Icon: Bot },
    { label: 'Connections', href: ws('connections'), Icon: Plug },
    { label: 'AI models', href: ws('ai-settings'), Icon: Cpu },
    { label: 'Governance', href: ws('governance'), Icon: Compass },
  ];
  return (
    <div className="w-[212px] shrink-0 overflow-y-auto border-r border-border bg-card p-2.5">
      <div className="ctx-label px-2 pb-1.5 pt-1">Personal</div>
      <div className="ctx-item active"><User className="h-3.5 w-3.5 shrink-0" /><span className="flex-1">Preferences</span></div>
      <div className="ctx-label px-2 pb-1.5 pt-4">Workspace</div>
      {items.map((i) => (
        <Link key={i.label} href={i.href} className="ctx-item">
          <i.Icon className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /><span className="flex-1">{i.label}</span>
        </Link>
      ))}
    </div>
  );
}

// ── Personal preferences: Appearance (real: theme + accent) + Defaults ─────────
function PreferencesSection() {
  const { theme, setTheme } = useTheme();
  const { palette, setPalette } = usePalette();
  const [mounted, setMounted] = useState(false);
  const [density, setDensity] = useState('comfortable');
  const [home, setHome] = useState('/builder');
  const [canvasMode, setCanvasMode] = useState('split');
  useEffect(() => {
    setMounted(true);
    try {
      setDensity(localStorage.getItem('settings.density') || 'comfortable');
      setHome(localStorage.getItem('settings.home') || '/builder');
      setCanvasMode(localStorage.getItem('settings.canvasMode') || 'split');
    } catch { /* ignore */ }
  }, []);
  const remember = (k: string, v: string, set: (v: string) => void) => { set(v); try { localStorage.setItem(k, v); } catch { /* ignore */ } };

  const themes = [
    { v: 'light', label: 'Light', Icon: Sun },
    { v: 'dark', label: 'Dark', Icon: Moon },
    { v: 'system', label: 'System', Icon: Monitor },
  ] as const;

  return (
    <div className="space-y-5">
      <div>
        <div className="text-[21px] font-semibold tracking-tight">Preferences</div>
        <div className="mt-0.5 text-[13.5px] text-muted-foreground">Only you see these. They follow you across workspaces.</div>
      </div>

      {/* Appearance */}
      <div className="overflow-hidden rounded-[14px] border border-border bg-card">
        <div className="border-b border-border px-[18px] py-[15px] text-[14px] font-semibold">Appearance</div>
        <div className="border-b border-border px-[18px] py-4">
          <div className="mb-2.5 text-[13px] font-medium">Theme</div>
          <div className="flex gap-2.5">
            {themes.map((t) => {
              const active = mounted && theme === t.v;
              return (
                <button key={t.v} onClick={() => setTheme(t.v)}
                  className={cn('flex-1 rounded-[11px] border p-2.5 text-left transition-colors', active ? 'border-primary bg-accent' : 'border-border hover:bg-muted/50')}>
                  <div className="flex h-[44px] items-center justify-center rounded-[7px] border border-border bg-muted/40 text-muted-foreground"><t.Icon className="h-4 w-4" /></div>
                  <div className={cn('mt-2 flex items-center gap-1.5 text-[12.5px] font-medium', active && 'text-primary')}>
                    {active && <Check className="h-3.5 w-3.5" />}{t.label}
                  </div>
                </button>
              );
            })}
          </div>
        </div>
        <div className="flex items-center gap-3.5 border-b border-border px-[18px] py-[15px]">
          <div className="flex-1"><div className="text-[13px] font-medium">Accent</div><div className="mt-px text-[12px] text-muted-foreground">Used for primary actions and active state.</div></div>
          <div className="flex gap-1.5">
            {PALETTES.map((p) => {
              const active = mounted && palette === p.id;
              return (
                <button key={p.id} title={p.label} onClick={() => setPalette(p.id)}
                  className={cn('h-6 w-6 rounded-full border border-border/40 ring-offset-2 ring-offset-card transition-shadow', active && 'ring-2 ring-ring')}
                  style={{ backgroundColor: p.color }} />
              );
            })}
          </div>
        </div>
        <div className="flex items-center gap-3.5 px-[18px] py-[15px]">
          <div className="flex-1"><div className="text-[13px] font-medium">Density</div><div className="mt-px text-[12px] text-muted-foreground">Row height across lists and tables.</div></div>
          <Segmented value={density} onChange={(v) => remember('settings.density', v, setDensity)}
            options={[{ v: 'comfortable', label: 'Comfortable' }, { v: 'compact', label: 'Compact' }]} />
        </div>
      </div>

      {/* Defaults */}
      <div className="overflow-hidden rounded-[14px] border border-border bg-card">
        <div className="border-b border-border px-[18px] py-[15px] text-[14px] font-semibold">Defaults</div>
        <div className="flex items-center gap-3.5 border-b border-border px-[18px] py-[15px]">
          <div className="flex-1"><div className="text-[13px] font-medium">Home screen</div><div className="mt-px text-[12px] text-muted-foreground">Where the logo takes you.</div></div>
          <select value={home} onChange={(e) => remember('settings.home', e.target.value, setHome)}
            className="h-[34px] min-w-[170px] rounded-[9px] border border-border bg-card px-2.5 text-[13px]">
            <option value="/builder">Ask</option>
            <option value="/products">Products</option>
            <option value="/documents">Documents</option>
            <option value="/inbox">Inbox</option>
          </select>
        </div>
        <div className="flex items-center gap-3.5 px-[18px] py-[15px]">
          <div className="flex-1"><div className="text-[13px] font-medium">Open artifacts in</div><div className="mt-px text-[12px] text-muted-foreground">Split canvas keeps the chat visible; overlay is full width.</div></div>
          <Segmented value={canvasMode} onChange={(v) => remember('settings.canvasMode', v, setCanvasMode)}
            options={[{ v: 'split', label: 'Split' }, { v: 'overlay', label: 'Overlay' }]} />
        </div>
      </div>
    </div>
  );
}

function Segmented({ value, onChange, options }: {
  value: string; onChange: (v: string) => void; options: { v: string; label: string }[];
}) {
  return (
    <div className="flex gap-0.5 rounded-[9px] border border-border bg-muted/50 p-[3px]">
      {options.map((o) => (
        <button key={o.v} onClick={() => onChange(o.v)}
          className={cn('h-[26px] rounded-[6px] px-3 text-[12px] font-medium transition-colors', value === o.v ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground')}>
          {o.label}
        </button>
      ))}
    </div>
  );
}