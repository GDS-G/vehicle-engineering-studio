import { useEffect, useMemo, useReducer, useState } from 'react';
import { api, ApiError, toCommand, type Edit, type OutlineData, type Project } from './api';
import type { Point } from './drawing';
import {
  basisFrom,
  bulges,
  curve,
  EMPTY_OUTLINE,
  follow,
  halfWidths,
  insertPoint,
  MOST_POINTS,
  movePoint,
  nearest,
  outdated,
  planProblem,
  problem,
  removePoint,
  sameShape,
  shapeOf,
  storedOutlines,
  toggleCorner,
  type Basis,
  type Kind,
  type Outline,
} from './outline';
import type { ProjectState } from './useProject';

/**
 * The outline, and for each point how the picture lay when it was placed there. A typed point has
 * none, because its millimetres do not come from a picture. Undo brings back both. `closed` means
 * that the person has finished the line. A plan outline still has two ends then.
 */
type Step = Outline & { on: (Basis | null)[] };
type Saved = OutlineData | null;
type State = {
  /** The outline in the project that this one started from. */
  base: Saved;
  /** The ID of the outline that is edited here. null: the first one that the project has. */
  id: string | null;
  /** The ID that a new outline gets. */
  fresh: string;
  /** The project revision of the last save from here. Older ones do not know that save yet. */
  since: number;
  /** What was sent since then without a certain answer. null stands for a removal. */
  sent: Saved[];
  kind: Kind;
  past: Step[];
  now: Step;
  future: Step[];
  selected: number | null;
  /** Changes with the same tag, such as one drag, are undone together. */
  tag: string;
};
export type Action =
  | { type: 'add'; at: Point; on: Basis }
  | { type: 'insert'; index: number; at: Point }
  /** Without `on`, the point still belongs to the picture it was placed on. */
  | { type: 'move'; index: number; at: Point; tag: string; on?: Basis | null }
  | { type: 'settle' }
  | { type: 'remove' | 'corner'; index: number }
  /** `reopen` goes on at the end of a finished plan outline. */
  | { type: 'close' | 'reopen' | 'clear' | 'undo' | 'redo' }
  /** After the picture was scaled or moved: take its older points along, or leave them where they are. */
  | { type: 'follow' | 'keep'; to: Basis }
  | { type: 'select'; index: number | null }
  /** From the project. `load` starts again with it, `take` can be undone, `rebase` keeps the line here. */
  | { type: 'load' | 'take' | 'rebase'; saved: Saved }
  | { type: 'sent'; saved: Saved }
  /** `id` is the outline that was saved or removed. */
  | { type: 'saved'; id: string; saved: Saved; revision: number };

/** The project says how the drawing lay, but not which points were typed. */
const opened = (saved: Saved): Step =>
  saved
    ? { points: saved.points, corners: saved.corners, closed: true, on: saved.points.map(() => basisFrom(saved.drawing)) }
    : { ...EMPTY_OUTLINE, on: [] };
const start = (kind: Kind): State => ({
  kind,
  base: null,
  id: null,
  fresh: crypto.randomUUID(),
  since: 0,
  sent: [],
  past: [],
  now: opened(null),
  future: [],
  selected: null,
  tag: '',
});
/** Goes on from this version. A line that the project does not have stays apart from all that it has. */
const onto = (state: State, saved: Saved): State => ({
  ...state,
  base: saved,
  id: saved?.outline_id ?? (state.now.points.length ? state.fresh : null),
  sent: [],
});

/** Whether saving would change the project. */
function differs(kind: Kind, now: Step, saved: Saved): boolean {
  if (!now.points.length || !saved) return now.points.length > 0 || saved !== null;
  return !now.closed || !sameShape(shapeOf(kind, now), saved);
}
const same = (a: Saved, b: Saved) => a === b || (a !== null && b !== null && a.outline_id === b.outline_id && sameShape(a, b));
const UNDO_STEPS = 200;
export const leastPoints = (kind: Kind) => (kind === 'side' ? 3 : 2);

function reduce(state: State, action: Action): State {
  const { past, now, future, selected } = state;
  const step = (next: Partial<Step>, select: number | null = selected, tag = ''): State => ({
    ...state,
    past: tag && tag === state.tag ? past : [...past, now].slice(-UNDO_STEPS),
    now: { ...now, ...next },
    future: [],
    selected: select,
    tag,
  });
  const full = now.points.length >= MOST_POINTS;
  switch (action.type) {
    case 'add':
      if (full || now.closed) return state;
      return step({ points: [...now.points, action.at], on: [...now.on, action.on] }, now.points.length);
    case 'insert':
      if (full) return state;
      // It lies on the line, so it belongs to the same picture as the point before it.
      return step(
        { ...insertPoint(now, action.index, action.at), on: now.on.toSpliced(action.index, 0, now.on[action.index - 1] ?? null) },
        action.index,
      );
    case 'move':
      return step(
        {
          ...movePoint(now, action.index, action.at),
          on: action.on === undefined ? now.on : now.on.with(action.index, action.on),
        },
        action.index,
        action.tag,
      );
    case 'settle':
      return { ...state, tag: '' };
    case 'remove': {
      const left = removePoint(now, action.index);
      const next = left.points.length ? Math.min(action.index, left.points.length - 1) : null;
      return step({ ...left, on: now.on.toSpliced(action.index, 1) }, next);
    }
    case 'corner':
      return step(toggleCorner(now, action.index));
    case 'close':
      return now.closed || now.points.length < leastPoints(state.kind) ? state : step({ closed: true }, null);
    case 'reopen':
      return state.kind === 'plan' && now.closed ? step({ closed: false }, now.points.length - 1) : state;
    case 'clear':
      return now.points.length ? step({ ...EMPTY_OUTLINE, on: [] }, null) : state;
    case 'follow':
    case 'keep': {
      const { to } = action;
      const old = now.on.map((was) => outdated(was, to));
      const points = now.points.map((p, i) => (old[i] && action.type === 'follow' ? follow(p, now.on[i]!, to) : p));
      return step({ points, on: now.on.map((was, i) => (old[i] ? to : was)) });
    }
    case 'load':
      return onto({ ...state, now: opened(action.saved), past: [], future: [], selected: null, tag: '' }, action.saved);
    case 'take':
      return onto(step(opened(action.saved), null), action.saved);
    case 'rebase':
      return onto(state, action.saved);
    case 'sent':
      return { ...state, sent: [...state.sent, action.saved] };
    case 'saved':
      // After a removal the editor may hold the next outline of the project already.
      return { ...(action.saved || state.id === action.id ? onto(state, action.saved) : state), since: action.revision };
    case 'select':
      return { ...state, selected: action.index, tag: '' };
    case 'undo':
    case 'redo': {
      const undo = action.type === 'undo';
      const next = undo ? past.at(-1) : future[0];
      if (!next) return state;
      return {
        ...state,
        past: undo ? past.slice(0, -1) : [...past, now],
        now: next,
        future: undo ? [now, ...future] : future.slice(1),
        selected: selected !== null && selected < next.points.length ? selected : null,
        tag: '',
      };
    }
  }
}

/** The line as it is drawn. */
export const drawn = (kind: Kind, outline: Outline) => (kind === 'side' ? curve(outline) : halfWidths(outline));

/** Sends an edit of an outline on the latest revision, one at a time. */
export function useSave(projectId: string, { latest, busy, refresh, setNotice }: ProjectState) {
  const [saving, setSaving] = useState(false);
  /**
   * Returns why it was not saved, or the revision that has it. A lost answer needs no resend of the same command:
   * if the edit arrived, the next try is refused as out of date.
   */
  async function save(edit: Edit, done: string, arrived: (project: Project) => boolean): Promise<string | number> {
    if (!latest || busy || saving) return 'The window is busy. Try again in a moment.';
    setSaving(true);
    try {
      const result = await api.submit(toCommand(projectId, latest.project.revision, edit));
      await refresh();
      setNotice({ text: `${done} in revision ${result.new_revision}.` });
      return result.new_revision;
    } catch (e) {
      const { status, code, message } = e as ApiError;
      const unknown = status === 0 || status >= 500;
      if (code !== 'stale_revision' && !unknown) return message;
      const now = await refresh();
      if (now && arrived(now.project)) {
        setNotice({ text: `${done}. The project is at revision ${now.project.revision}.` });
        return now.project.revision;
      }
      return unknown
        ? `${message.replace(/\.?$/, '.')} It is not certain that this was saved. Try again.`
        : 'The project has changed in the meantime, so nothing was saved. Look at it and try again.';
    } finally {
      setSaving(false);
    }
  }
  return { save, busy: busy || saving };
}

/** One outline of this window. The project's own changes only when the person saves. */
export function useOutline(kind: Kind, project: Project | undefined) {
  const [state, act] = useReducer(reduce, kind, start);
  const { now, base, id, since, sent, selected } = state;
  const all = storedOutlines(project?.outlines, kind);
  const found = (id === null ? all[0] : all.find((o) => o.outline_id === id)) ?? null;
  const saved = project && project.revision >= since ? found : base;
  // Without changes here, a removal by somebody else still leaves a line that only this window has.
  const changed = useMemo(
    () => differs(kind, now, saved) && (differs(kind, now, base) || saved === null),
    [kind, now, base, saved],
  );
  // The project has another version than this one started from, and it was not sent from here.
  // The person decides, not the window.
  const conflict = useMemo(
    () => changed && !same(base, saved) && !sent.some((each) => same(each, saved)),
    [changed, base, saved, sent],
  );
  useEffect(() => {
    if (saved === base || conflict) return;
    act({ type: differs(kind, now, saved) && !changed ? 'load' : 'rebase', saved });
  }, [kind, saved, base, now, changed, conflict]);
  const done = now.closed;
  const outline = useMemo<Outline>(
    () => ({ points: now.points, corners: now.corners, closed: done && kind === 'side' }),
    [now, done, kind],
  );
  const line = useMemo(() => drawn(kind, outline), [outline, kind]);
  const wrong = useMemo(
    () => (kind === 'side' ? problem(outline, line) : planProblem(outline, done)),
    [outline, line, kind, done],
  );
  const past = useMemo(() => (wrong ? [] : bulges(outline, kind)), [outline, wrong, kind]);
  return {
    kind,
    /** For an outline that the project does not have yet. */
    id: state.fresh,
    saved,
    changed,
    conflict,
    outline,
    /** The person has finished the line. */
    done,
    on: now.on,
    line,
    /** Why the outline is not usable yet, or null. */
    wrong,
    /** Where the line goes past the outermost point. */
    bulges: past,
    selected,
    canUndo: state.past.length > 0,
    canRedo: state.future.length > 0,
    act,
    nearest: (to: Point) => nearest(outline, to),
  };
}
export type OutlineEditor = ReturnType<typeof useOutline>;

/** Undo and redo work from everywhere except text fields, which have their own. */
export function undoKey(event: KeyboardEvent) {
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return null;
  const key = event.key.toLowerCase();
  if (key === 'z') return event.shiftKey ? 'redo' : 'undo';
  return key === 'y' ? 'redo' : null;
}
