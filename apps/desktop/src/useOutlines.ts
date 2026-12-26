import { useEffect, useMemo, useReducer, useState } from 'react';
import { api, ApiError, toCommand, type Edit, type OutlineData, type Project } from './api';
import type { Point } from './drawing';
import {
  basisFrom,
  bulges,
  curve,
  endProblem,
  EMPTY_OUTLINE,
  follow,
  freeName,
  halfWidths,
  insertPoint,
  isExtra,
  isHalf,
  MOST_POINTS,
  movePoint,
  nearest,
  outdated,
  panelProblem,
  planProblem,
  problem,
  removePoint,
  sameShape,
  shapeOf,
  storedOutlines,
  tiltFrom,
  toggleCorner,
  type Basis,
  type Body,
  type Extra,
  type Kind,
  type Outline,
  type Part,
  type Plane,
  type Tilt,
} from './outline';
import type { ProjectState } from './useProject';

/**
 * The outline, and for each point how the picture lay when it was placed there. A typed point has
 * none, because its millimetres do not come from a picture. Undo brings back both. `closed` means
 * that the person has finished the line. The outline of a half still has two ends then, and a panel line too unless it is
 * a `ring`. Only an opening and a panel line have a name here.
 */
type Step = Outline & { on: (Basis | null)[]; name: string; ring: boolean; panel: Part | null; tilt: Tilt | null };
type Saved = OutlineData | null;
type State = {
  /** The outline in the project that this one started from. */
  base: Saved;
  /** The ID of the outline that is edited here. null: the first one that the project has, or for an opening the fresh one. */
  id: string | null;
  /** The ID that a new outline gets. */
  fresh: string;
  /** The project revision of the last save from here. Older ones do not know that save yet. */
  since: number;
  /** What was sent since then without a certain answer. null stands for a removal. */
  sent: Saved[];
  kind: Kind;
  plane: Plane;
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
  | { type: 'name'; name: string }
  /** What a panel line belongs to. A new name may come with it. */
  | { type: 'part'; panel: Part | null; name: string }
  | { type: 'tilt'; tilt: Tilt | null; tag: string }
  /** `ring` joins the ends of a panel line. */
  | { type: 'close'; ring?: boolean }
  /** `reopen` goes on at the end of a finished line that may have two ends. */
  | { type: 'reopen' | 'clear' | 'undo' | 'redo' }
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
    ? {
        ...{ points: saved.points, corners: saved.corners, closed: true, ring: saved.closed },
        ...{ on: saved.points.map(() => basisFrom(saved.drawing)), tilt: tiltFrom(saved.drawing) },
        ...{ name: saved.slug, panel: saved.panel ?? null },
      }
    : { ...EMPTY_OUTLINE, ring: false, on: [], tilt: null, name: '', panel: null };
/** The line itself. `closed` of a step only says that it is finished. */
const lineOf = (kind: Kind, now: Step): Outline => ({
  points: now.points,
  corners: now.corners,
  closed: now.closed && (kind === 'panel' ? now.ring : !isHalf(kind)),
});
const start = (kind: Kind, plane: Plane = isExtra(kind) ? 'side' : kind): State => ({
  kind,
  plane,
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
  return !now.closed || !sameShape(shapeOf(kind, { ...now, ...lineOf(kind, now) }), saved) || (isExtra(kind) && now.name !== saved.slug);
}
/** Whether two versions in the project say the same. A silhouette cannot be renamed here. */
export const sameStored = (a: Saved, b: Saved) =>
  a === b ||
  (a !== null && b !== null && a.outline_id === b.outline_id && sameShape(a, b) && (a.use === 'silhouette' || a.slug === b.slug));
const UNDO_STEPS = 200;
export const leastPoints = (kind: Kind) => (isHalf(kind) || kind === 'panel' ? 2 : 3);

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
    case 'name':
      return action.name === now.name ? state : step({ name: action.name }, selected, 'name');
    case 'part':
      return action.panel === now.panel ? state : step({ panel: action.panel, name: action.name });
    case 'tilt':
      return step({ tilt: action.tilt }, selected, action.tag);
    case 'close': {
      const ring = action.ring ?? false;
      return now.closed || now.points.length < (ring ? 3 : leastPoints(state.kind)) ? state : step({ closed: true, ring }, null);
    }
    case 'reopen':
      return (isHalf(state.kind) || state.kind === 'panel') && now.closed ? step({ closed: false }, now.points.length - 1) : state;
    case 'clear':
      return now.points.length ? step({ ...EMPTY_OUTLINE, ring: false, on: [] }, null) : state;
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
      return onto(step({ ...opened(action.saved), name: action.saved?.slug ?? now.name }, null), action.saved);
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
export const drawn = (kind: Kind, outline: Outline) => (kind === 'plan' ? halfWidths(outline) : curve(outline));

/** Sends one edit at a time, on the latest revision. */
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

/** Everything that follows from the line alone. Moving one line leaves the results of the others as they are. */
const worked = new WeakMap<Step, ReturnType<typeof work>>();
function work({ kind, plane, now }: State) {
  const outline = lineOf(kind, now);
  const line = drawn(kind, outline);
  const wrong =
    kind === 'plan'
      ? planProblem(outline, now.closed)
      : kind === 'panel'
        ? panelProblem(outline, line, plane, now.closed)
        : kind === 'front' || kind === 'rear'
          ? endProblem(outline, line, now.closed)
          : problem(outline, line, plane);
  return { outline, line, wrong, bulges: wrong ? [] : bulges(outline, kind) };
}
function worksOf(state: State) {
  const found = worked.get(state.now) ?? work(state);
  worked.set(state.now, found);
  return found;
}

/** How a line stands against the project. The project's own changes only when the person saves. */
function compared({ kind, now, base, id, fresh, since, sent }: State, project: Project | undefined) {
  const all = storedOutlines(project?.outlines, kind);
  const own = id ?? (isExtra(kind) ? fresh : null);
  const found = (own === null ? all[0] : all.find((o) => o.outline_id === own)) ?? null;
  const saved = project && project.revision >= since ? found : base;
  // Without changes here, a removal by somebody else still leaves a line that only this window has.
  const changed = differs(kind, now, saved) && (differs(kind, now, base) || saved === null);
  // The project has another version than this one started from, and it was not sent from here.
  // The person decides, not the window.
  const conflict = changed && !sameStored(base, saved) && !sent.some((each) => sameStored(each, saved));
  /** What brings the line up to the project, or null. */
  const update: Action | null =
    saved === base || conflict ? null : { type: differs(kind, now, saved) && !changed ? 'load' : 'rebase', saved };
  return { saved, changed, conflict, update };
}
function editorOf(state: State, project: Project | undefined, act: (action: Action) => void) {
  const { saved, changed, conflict } = compared(state, project);
  const works = worksOf(state);
  return {
    kind: state.kind,
    plane: state.plane,
    /** For an outline that the project does not have yet. It also tells the lines of this window apart. */
    id: state.fresh,
    /** Only of an opening or a panel line. */
    name: state.now.name,
    panel: state.now.panel,
    /** As it would be saved, so without a tilt of another picture. */
    drawing: shapeOf(state.kind, { ...state.now, ...works.outline }).drawing,
    tilt: state.now.tilt,
    saved,
    changed,
    conflict,
    ...works,
    /** The person has finished the line. */
    done: state.now.closed,
    on: state.now.on,
    selected: state.selected,
    canUndo: state.past.length > 0,
    canRedo: state.future.length > 0,
    act,
    nearest: (to: Point) => nearest(works.outline, to),
  };
}
export type OutlineEditor = ReturnType<typeof editorOf>;

/** One of the outlines of the body in this window. */
export function useOutline(kind: Body, project: Project | undefined): OutlineEditor {
  const [state, act] = useReducer(reduce, kind, start);
  useEffect(() => {
    const { update } = compared(state, project);
    if (update) act(update);
  }, [state, project]);
  return useMemo(() => editorOf(state, project, act), [state, project]);
}

type Extras = {
  all: State[];
  /** The line that is chosen in each plane, by its ID in this window. */
  chosen: Partial<Record<Plane, string | null>>;
};
type ExtraAction =
  | { to: string; action: Action }
  | { type: 'add'; kind: Extra; plane: Plane; name: string }
  | { type: 'choose'; plane: Plane; id: string | null }
  | { type: 'sync'; project: Project };

/** An opening or a panel line without points is only worth keeping while it is chosen, or as long as the project has it. */
const worth = ({ all, chosen }: Extras): Extras => ({
  chosen,
  all: all.filter((s) => s.now.points.length > 0 || s.base !== null || chosen[s.plane] === s.fresh),
});
function reduceExtras(state: Extras, action: ExtraAction): Extras {
  if ('to' in action) {
    return { ...state, all: state.all.map((s) => (s.fresh === action.to ? reduce(s, action.action) : s)) };
  }
  if (action.type === 'choose') return worth({ ...state, chosen: { ...state.chosen, [action.plane]: action.id } });
  if (action.type === 'add') {
    const next = start(action.kind, action.plane);
    next.now = { ...next.now, name: action.name };
    return worth({ all: [...state.all, next], chosen: { ...state.chosen, [action.plane]: next.fresh } });
  }
  const { project } = action;
  const all = state.all.map((s) => {
    const { update } = compared(s, project);
    return update ? reduce(s, update) : s;
  });
  // A project from before the last save here may still show a line that was removed since.
  const known = new Set(all.map((s) => s.id ?? s.fresh));
  const since = Math.max(0, ...all.map((s) => s.since));
  const more = project.revision < since ? [] : extrasOf(project.outlines).filter((o) => !known.has(o.outline_id));
  const added = more.map((o) => reduce({ ...start(o.use as Extra, o.view), id: o.outline_id }, { type: 'load', saved: o }));
  return !added.length && all.every((s, i) => s === state.all[i]) ? state : { ...state, all: [...all, ...added] };
}

/** The openings and panel lines of a project. */
export const extrasOf = (all: OutlineData[] | undefined) => (['opening', 'panel'] as const).flatMap((kind) => storedOutlines(all, kind));

/** All openings and panel lines of this window. Each is edited and saved like the side outline, as a revision of its own. */
export function useExtras(project: Project | undefined) {
  const [state, act] = useReducer(reduceExtras, { all: [], chosen: {} });
  useEffect(() => {
    if (project) act({ type: 'sync', project });
  }, [state, project]);
  const editors = useMemo(
    () => state.all.map((s) => editorOf(s, project, (action) => act({ to: s.fresh, action }))),
    [state, project],
  );
  return {
    editors,
    chosen: (plane: Plane) => editors.find((e) => e.id === state.chosen[plane]) ?? null,
    choose: (plane: Plane, id: string | null) => act({ type: 'choose', plane, id }),
    add: (kind: Extra, plane: Plane) => {
      const taken = [...editors.map((e) => e.name), ...(project?.outlines ?? []).map((o) => o.slug)];
      act({ type: 'add', kind, plane, name: freeName(kind === 'opening' ? 'opening' : 'panel-line', taken) });
    },
  };
}

/** Undo and redo work from everywhere except text fields, which have their own. */
export function undoKey(event: KeyboardEvent) {
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return null;
  const key = event.key.toLowerCase();
  if (key === 'z') return event.shiftKey ? 'redo' : 'undo';
  return key === 'y' ? 'redo' : null;
}
