'use client';

import { useState, useEffect } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  Plus,
  Search,
  Tag,
  MoreHorizontal,
  Edit,
  Trash2,
  RefreshCw,
  Palette,
} from 'lucide-react';
import Link from '@/components/app-link';

const PRESET_COLORS = [
  { name: 'Red', value: '#EF4444' },
  { name: 'Orange', value: '#F97316' },
  { name: 'Amber', value: '#F59E0B' },
  { name: 'Yellow', value: '#EAB308' },
  { name: 'Lime', value: '#84CC16' },
  { name: 'Green', value: '#10B981' },
  { name: 'Teal', value: '#14B8A6' },
  { name: 'Cyan', value: '#06B6D4' },
  { name: 'Blue', value: '#3B82F6' },
  { name: 'Indigo', value: '#6366F1' },
  { name: 'Violet', value: '#8B5CF6' },
  { name: 'Purple', value: '#A855F7' },
  { name: 'Pink', value: '#EC4899' },
  { name: 'Rose', value: '#F43F5E' },
  { name: 'Gray', value: '#64748B' },
];

interface Label {
  id: string;
  name: string;
  description: string;
  color: string;
  issueCount: number;
}

const initialLabels: Label[] = [
  { id: '1', name: 'bug', description: "Something isn't working", color: '#EF4444', issueCount: 4 },
  { id: '2', name: 'feature', description: 'New feature or request', color: '#10B981', issueCount: 6 },
  { id: '3', name: 'enhancement', description: 'Improvement to existing feature', color: '#84CC16', issueCount: 3 },
  { id: '4', name: 'documentation', description: 'Improvements or additions to documentation', color: '#8B5CF6', issueCount: 2 },
  { id: '5', name: 'ui', description: 'User interface changes', color: '#3B82F6', issueCount: 5 },
  { id: '6', name: 'performance', description: 'Performance improvements', color: '#F59E0B', issueCount: 2 },
  { id: '7', name: 'security', description: 'Security-related changes', color: '#DC2626', issueCount: 1 },
  { id: '8', name: 'testing', description: 'Testing improvements', color: '#06B6D4', issueCount: 1 },
  { id: '9', name: 'devops', description: 'CI/CD and deployment', color: '#64748B', issueCount: 2 },
  { id: '10', name: 'priority:high', description: 'High priority', color: '#DC2626', issueCount: 3 },
  { id: '11', name: 'priority:low', description: 'Low priority', color: '#94A3B8', issueCount: 1 },
  { id: '12', name: 'good first issue', description: 'Good for newcomers', color: '#A855F7', issueCount: 2 },
  { id: '13', name: 'help wanted', description: 'Extra attention is needed', color: '#0EA5E9', issueCount: 1 },
  { id: '14', name: 'wontfix', description: 'This will not be worked on', color: '#64748B', issueCount: 0 },
  { id: '15', name: 'duplicate', description: 'This issue or pull request already exists', color: '#94A3B8', issueCount: 0 },
];

export default function LabelsPage() {
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;

  const [labels, setLabels] = useState<Label[]>([]);  // real data only
  const [search, setSearch] = useState('');

  // Fetch labels from API
  useEffect(() => {
    apiFetch<any[]>(`/repos/${owner}/${repo}/issues/labels`)
      .then((data) => {
        const mapped: Label[] = data.map((l: any) => ({
          id: l.id,
          name: l.name,
          description: l.description || '',
          color: l.color,
          issueCount: l.issue_count ?? 0,
        }));
        setLabels(mapped);
      })
      .catch(() => setLabels([]));
  }, [owner, repo]);
  const [showCreateDialog, setShowCreateDialog] = useState(false);
  const [editingLabel, setEditingLabel] = useState<Label | null>(null);

  // Form state
  const [formName, setFormName] = useState('');
  const [formDescription, setFormDescription] = useState('');
  const [formColor, setFormColor] = useState('#3B82F6');

  const filteredLabels = labels.filter(
    (l) =>
      l.name.toLowerCase().includes(search.toLowerCase()) ||
      l.description.toLowerCase().includes(search.toLowerCase())
  );

  const handleCreate = async () => {
    if (!formName.trim()) return;
    const newLabel: Label = {
      id: `label-${Date.now()}`,
      name: formName.trim(),
      description: formDescription.trim(),
      color: formColor,
      issueCount: 0,
    };
    setLabels((prev) => [...prev, newLabel]);
    resetForm();
    setShowCreateDialog(false);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/labels`, {
        method: 'POST',
        body: JSON.stringify({ name: newLabel.name, description: newLabel.description, color: newLabel.color }),
      });
    } catch (err) {
      // Keep optimistic UI even if API fails
      console.error('Failed to create label via API:', err);
    }
  };

  const handleEdit = async () => {
    if (!editingLabel || !formName.trim()) return;
    const id = editingLabel.id;
    const payload = {
      name: formName.trim(),
      description: formDescription.trim(),
      color: formColor,
    };
    resetForm();
    setEditingLabel(null);
    try {
      const updated = await apiFetch<any>(`/repos/${owner}/${repo}/issues/labels/${id}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      });
      setLabels((prev) =>
        prev.map((l) =>
          l.id === id
            ? { ...l, name: updated.name, description: updated.description || '', color: updated.color }
            : l
        )
      );
    } catch (err) {
      console.error('Failed to update label via API:', err);
    }
  };

  const handleDelete = async (id: string) => {
    const prevLabels = labels;
    setLabels((prev) => prev.filter((l) => l.id !== id));
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/labels/${id}`, {
        method: 'DELETE',
      });
    } catch (err) {
      console.error('Failed to delete label via API:', err);
      // Roll back optimistic removal on failure
      setLabels(prevLabels);
    }
  };

  const resetForm = () => {
    setFormName('');
    setFormDescription('');
    setFormColor('#3B82F6');
  };

  const openEditDialog = (label: Label) => {
    setFormName(label.name);
    setFormDescription(label.description);
    setFormColor(label.color);
    setEditingLabel(label);
  };

  const randomColor = () => {
    const preset = PRESET_COLORS[Math.floor(Math.random() * PRESET_COLORS.length)];
    setFormColor(preset.value);
  };

  const sortedLabels = [...filteredLabels].sort((a, b) => a.name.localeCompare(b.name));

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-[18px] font-bold leading-none tracking-tight">
            <Tag className="h-[18px] w-[18px]" />
            <span>Labels</span>
          </h1>
          <p className="text-muted-foreground text-[12.5px] mt-1.5">
            {labels.length} labels
          </p>
        </div>
        <Button size="sm" onClick={() => { resetForm(); setShowCreateDialog(true); }}>
          <Plus className="h-4 w-4 mr-1.5" />
          New label
        </Button>
      </div>

      {/* Search */}
      <div className="relative max-w-md">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
        <Input
          placeholder="Search labels..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="h-8 pl-8 text-[13px]"
        />
      </div>

      {/* Labels list */}
      <div className="rounded-xl border border-border overflow-hidden">
        <div className="px-4 py-2 bg-muted border-b border-border text-[12.5px] font-medium text-muted-foreground">
          {sortedLabels.length} label{sortedLabels.length !== 1 ? 's' : ''}
        </div>

        <div className="divide-y divide-border">
          {sortedLabels.map((label) => (
            <div
              key={label.id}
              className="flex items-center justify-between px-4 py-2 transition-colors hover:bg-muted/60"
            >
              <div className="flex items-center gap-3 flex-1 min-w-0">
                {/* Color dot + name badge */}
                <Badge
                  variant="outline"
                  className="text-[12px] px-2 py-0 font-medium leading-5"
                  style={{
                    backgroundColor: `${label.color}18`,
                    borderColor: label.color,
                    color: label.color,
                  }}
                >
                  {label.name}
                </Badge>

                {/* Description */}
                <span className="text-[13px] text-muted-foreground truncate">
                  {label.description}
                </span>
              </div>

              <div className="flex items-center gap-4 flex-shrink-0">
                {/* Issue count */}
                <Link
                  href={`/${owner}/${repo}/issues?label=${label.name}`}
                  className="text-[12.5px] tabular-nums text-muted-foreground hover:text-primary"
                >
                  {label.issueCount} issue{label.issueCount !== 1 ? 's' : ''}
                </Link>

                {/* Actions */}
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button variant="ghost" size="sm" className="h-7 w-7 p-0">
                      <MoreHorizontal className="h-4 w-4" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    <DropdownMenuItem onClick={() => openEditDialog(label)}>
                      <Edit className="h-4 w-4 mr-2" />
                      Edit
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      className="text-red-600"
                      onClick={() => handleDelete(label.id)}
                    >
                      <Trash2 className="h-4 w-4 mr-2" />
                      Delete
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            </div>
          ))}

          {sortedLabels.length === 0 && (
            <div className="py-12 text-center">
              <Tag className="h-10 w-10 text-muted-foreground mx-auto mb-3" />
              <p className="text-muted-foreground">
                {search ? 'No labels match your search.' : 'No labels yet.'}
              </p>
            </div>
          )}
        </div>
      </div>

      {/* Create / Edit Dialog */}
      <Dialog
        open={showCreateDialog || editingLabel !== null}
        onOpenChange={(open) => {
          if (!open) {
            setShowCreateDialog(false);
            setEditingLabel(null);
            resetForm();
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{editingLabel ? 'Edit label' : 'Create a new label'}</DialogTitle>
            <DialogDescription>
              {editingLabel
                ? 'Update the label name, description, and color.'
                : 'Labels help you categorize and filter issues.'}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-2">
            {/* Preview */}
            <div className="flex items-center gap-2">
              <span className="text-sm text-muted-foreground">Preview:</span>
              <Badge
                variant="outline"
                className="text-sm px-3 py-1 font-medium"
                style={{
                  backgroundColor: `${formColor}18`,
                  borderColor: formColor,
                  color: formColor,
                }}
              >
                {formName || 'label preview'}
              </Badge>
            </div>

            {/* Name */}
            <div className="space-y-1">
              <label className="text-sm font-medium">Label name</label>
              <Input
                placeholder="e.g. bug, feature, enhancement"
                value={formName}
                onChange={(e) => setFormName(e.target.value)}
              />
            </div>

            {/* Description */}
            <div className="space-y-1">
              <label className="text-sm font-medium">Description</label>
              <Input
                placeholder="Optional description"
                value={formDescription}
                onChange={(e) => setFormDescription(e.target.value)}
              />
            </div>

            {/* Color */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label className="text-sm font-medium">Color</label>
                <Button variant="ghost" size="sm" onClick={randomColor}>
                  <RefreshCw className="h-3 w-3 mr-1" />
                  Random
                </Button>
              </div>
              <div className="flex items-center gap-2">
                <div
                  className="h-9 w-9 rounded-md border flex-shrink-0"
                  style={{ backgroundColor: formColor }}
                />
                <Input
                  value={formColor}
                  onChange={(e) => setFormColor(e.target.value)}
                  placeholder="#3B82F6"
                  className="font-mono"
                />
              </div>
              <div className="flex flex-wrap gap-1.5">
                {PRESET_COLORS.map((c) => (
                  <button
                    key={c.value}
                    type="button"
                    className="h-6 w-6 rounded-full border-2 transition-transform hover:scale-110"
                    style={{
                      backgroundColor: c.value,
                      borderColor: formColor === c.value ? 'white' : 'transparent',
                      boxShadow: formColor === c.value ? `0 0 0 2px ${c.value}` : 'none',
                    }}
                    onClick={() => setFormColor(c.value)}
                    title={c.name}
                  />
                ))}
              </div>
            </div>
          </div>

          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => {
                setShowCreateDialog(false);
                setEditingLabel(null);
                resetForm();
              }}
            >
              Cancel
            </Button>
            <Button
              onClick={editingLabel ? handleEdit : handleCreate}
              disabled={!formName.trim()}
            >
              {editingLabel ? 'Save changes' : 'Create label'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}