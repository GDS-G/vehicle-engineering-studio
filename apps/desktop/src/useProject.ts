import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError, toCommand, type Edit, type FindingData, type Instance, type Part, type Project } from './api';
import type { Command } from './contracts.gen';
import { findingKey, parseMm, type Vec3 } from './model';
import { sampleEdits } from './sample';

/** A snapshot and the findings of that same revision, always replaced together. */
export type Loaded = { project: Project; findings: FindingData[] };

/** An unsaved move. It is only ever a proposal against baseRevision. */
export type Draft = {
  instanceId: string;
  slug: string;
  baseRevision: number;
  from: Vec3;
  parentId: string | null;
  text: [string, string, string];
  /** Sent, but no answer arrived. Resent unchanged, so it cannot apply twice. */
  pending?: Command;
  error?: string;
};
export type Notice = { text: string; bad?: boolean };

export const draftValue = (draft: Draft): Vec3 | null => {
  const values = draft.text.map(parseMm);
  return values.some((v) => v === null) ? null : (values as Vec3);
};

export function useProject(projectId: string) {
  const [latest, setLatest] = useState<Loaded | null>(null);
  const [past, setPast] = useState<Loaded | null>(null);
  const [failure, setFailure] = useState('');
  const [draft, setDraft] = useState<Draft | null>(null);
  const [notice, setNotice] = useState<Notice>({ text: '' });
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState<{ done: number; total: number } | null>(null);
  const cache = useRef(new Map<number, Project>());
  const live = useRef(true);

  const refresh = useCallback(async (): Promise<Loaded | null> => {
    try {
      const project = await api.snapshot(projectId);
      const findings = await api.findings(projectId, project.revision);
      cache.current.set(project.revision, project);
      const next = { project, findings };
      if (live.current) {
        // Answers can arrive out of order. Never step back to an older revision.
        setLatest((old) => (old && old.project.revision > project.revision ? old : next));
        setFailure('');
      }
      return next;
    } catch (e) {
      if (live.current) setFailure((e as ApiError).message);
      return null;
    }
  }, [projectId]);

  useEffect(() => {
    live.current = true;
    void refresh();
    const onFocus = () => void refresh();
    window.addEventListener('focus', onFocus);
    return () => {
      live.current = false;
      window.removeEventListener('focus', onFocus);
    };
  }, [refresh]);

  useEffect(() => {
    if (!draft) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [draft]);

  /** Revisions never change once written, so cached ones stay valid. */
  const revision = useCallback(
    async (n: number): Promise<Project> => {
      const known = cache.current.get(n);
      if (known) return known;
      const project = await api.snapshot(projectId, n);
      cache.current.set(n, project);
      return project;
    },
    [projectId],
  );

  async function view(n: number | null) {
    if (n === null || n === latest?.project.revision) return setPast(null);
    try {
      const [project, findings] = await Promise.all([revision(n), api.findings(projectId, n)]);
      if (live.current) setPast({ project, findings });
    } catch (e) {
      setNotice({ text: `Revision ${n} could not be opened. ${(e as ApiError).message}`, bad: true });
    }
  }

  function edit(item: Instance, axis: number, text: string) {
    setDraft((old) => {
      const from = item.transform.translation_mm;
      const base: Draft =
        old?.instanceId === item.instance_id
          ? old
          : {
              instanceId: item.instance_id,
              slug: item.slug,
              baseRevision: latest!.project.revision,
              from,
              parentId: item.parent_id,
              text: from.map(String) as Draft['text'],
            };
      const next = [...base.text] as Draft['text'];
      next[axis] = text;
      // Compare text, not numbers. "50." is on the way to "50.5" and must not be reset to "50".
      const untouched = next.every((t, i) => t === String(base.from[i]));
      return untouched ? null : { ...base, text: next, error: undefined };
    });
  }

  /** Send the move. After a conflict this is called again to place it on the newer revision. */
  async function apply() {
    const value = draft && draftValue(draft);
    const item = latest?.project.assembly?.instances.find((i) => i.instance_id === draft?.instanceId);
    if (!draft || !latest || busy) return;
    if (!draft.pending && (!value || !item)) return;
    const command =
      draft.pending ??
      toCommand(projectId, latest.project.revision, {
        operation: 'attach_component',
        args: { ...item!, transform: { ...item!.transform, translation_mm: value! } },
      });
    setBusy(true);
    try {
      const result = await api.submit(command);
      const before = new Set(latest.findings.map(findingKey));
      const now = await refresh();
      setDraft(null);
      const keys = new Set(now?.findings.map(findingKey));
      const added = [...keys].filter((k) => !before.has(k));
      const cleared = [...before].filter((k) => !keys.has(k)).length;
      setFresh(new Set(added));
      const change = [
        added.length && `${added.length} new`,
        cleared && `${cleared} cleared`,
      ].filter(Boolean);
      const effect = now ? ` Findings: ${change.join(', ') || 'no change'}.` : '';
      setNotice({ text: `Moved ${draft.slug} in revision ${result.new_revision}.${effect}` });
    } catch (e) {
      const error = e as ApiError;
      if (error.code === 'stale_revision') {
        // Loading the newer revision is what turns the draft into a visible conflict.
        await refresh();
        setDraft({ ...draft, pending: undefined, error: undefined });
        setNotice({ text: `The move of ${draft.slug} was not saved. The project has changed.`, bad: true });
      } else if (error.status === 0 || error.status >= 500) {
        setDraft({ ...draft, pending: command, error: error.message });
      } else {
        setDraft({ ...draft, pending: undefined, error: error.message });
      }
    } finally {
      setBusy(false);
    }
  }

  /**
   * Send one edit on the latest revision. Returns why it was not saved, or an empty text. It needs no
   * resend after a lost answer: if the edit arrived, the next try is refused as out of date.
   */
  async function change(edit: Edit, done: string, arrived: (project: Project) => boolean): Promise<string> {
    if (!latest || busy) return 'The window is busy. Try again in a moment.';
    setBusy(true);
    try {
      const result = await api.submit(toCommand(projectId, latest.project.revision, edit));
      await refresh();
      setNotice({ text: `${done} in revision ${result.new_revision}.` });
      return '';
    } catch (e) {
      const { status, code, message } = e as ApiError;
      const unknown = status === 0 || status >= 500;
      if (code !== 'stale_revision' && !unknown) return message;
      const now = await refresh();
      if (now && arrived(now.project)) {
        setNotice({ text: `${done}. The project is at revision ${now.project.revision}.` });
        return '';
      }
      return unknown
        ? `${message.replace(/\.?$/, '.')} It is not certain that this was saved. Try again.`
        : 'The project has changed in the meantime, so nothing was saved. Look at it and try again.';
    } finally {
      setBusy(false);
    }
  }

  // A placement that got no answer. Asking again for the same part resends it unchanged.
  const unplaced = useRef<{ part: string; command: Command } | null>(null);
  /** Put a new part at the vehicle origin, so it can be seen. It is not a fitted position. True when done. */
  async function place(part: Part) {
    if (!latest || busy) return;
    const { project } = latest;
    const key = `${part.part_id}@${part.revision}`;
    const taken = new Set(project.assembly?.instances.map((i) => i.slug));
    let slug = part.slug;
    for (let n = 2; taken.has(slug); n++) slug = `${part.slug.slice(0, 90).replace(/[-_.]$/, '')}-${n}`;
    const command =
      unplaced.current?.part === key
        ? unplaced.current.command
        : toCommand(projectId, project.revision, {
            operation: 'attach_component',
            args: {
              instance_id: crypto.randomUUID(),
              slug,
              part_id: part.part_id,
              part_revision: part.revision,
              transform: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] },
            },
          });
    unplaced.current = null;
    setBusy(true);
    try {
      const result = await api.submit(command);
      await refresh();
      setNotice({
        text: `Placed ${part.slug} at the origin in revision ${result.new_revision}. This is for viewing, not a fitted position.`,
      });
      return true;
    } catch (e) {
      const { status, code, message } = e as ApiError;
      if (code === 'stale_revision') await refresh();
      const unknown = status === 0 || status >= 500;
      if (unknown) unplaced.current = { part: key, command };
      const reason = code === 'stale_revision' ? 'The project has changed. Try again.' : message;
      const text = unknown
        ? `${message.replace(/\.?$/, '.')} ${part.slug} may have been placed. Press Place at origin again to check.`
        : `${part.slug} was not placed. ${reason}`;
      setNotice({ text, bad: true });
    } finally {
      setBusy(false);
    }
  }

  // Commands still to send. A failed one stays first with its key, so Continue is safe.
  const queue = useRef<{ edits: ReturnType<typeof sampleEdits>; base: number; sent?: Command } | null>(null);
  async function loadSample() {
    if (!latest || busy) return;
    queue.current ??= { edits: sampleEdits(), base: latest.project.revision };
    const work = queue.current;
    const total = loading?.total ?? work.edits.length;
    setBusy(true);
    try {
      while (work.edits.length) {
        if (!live.current) return;
        setLoading({ done: total - work.edits.length, total });
        work.sent ??= toCommand(projectId, work.base, work.edits[0]);
        work.base = (await api.submit(work.sent)).new_revision;
        work.sent = undefined;
        work.edits.shift();
      }
      queue.current = null;
      setLoading(null);
      await refresh();
      setNotice({ text: `Loaded the synthetic sample with ${total} commands.` });
    } catch (e) {
      const error = e as ApiError;
      const now = await refresh();
      if (error.code === 'stale_revision' && now) {
        work.base = now.project.revision;
        work.sent = undefined;
      }
      setNotice({ text: `Sample loading stopped. ${error.message}`, bad: true });
    } finally {
      setBusy(false);
    }
  }

  return {
    latest,
    past,
    shown: past ?? latest,
    failure,
    draft,
    notice,
    fresh,
    busy,
    loading,
    refresh,
    revision,
    view,
    edit,
    apply,
    discard: () => {
      if (draft?.pending) void refresh();
      setDraft(null);
    },
    loadSample,
    place,
    change,
    setNotice,
  };
}
export type ProjectState = ReturnType<typeof useProject>;
