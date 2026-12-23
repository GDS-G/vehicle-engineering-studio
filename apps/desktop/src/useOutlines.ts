import { useMemo, useReducer } from 'react';
import type { Point } from './drawing';
import {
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
  toggleCorner,
  type Basis,
  type Kind,
  type Outline,
} from './outline';

/**
 * The outline, and for each point how the picture lay when it was placed there. A typed point has
 * none, because its millimetres do not come from a picture. Undo brings back both. `closed` means
 * that the person has finished the line. A plan outline still has two ends then.
 */
type Step = Outline & { on: (Basis | null)[] };
type State = {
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
  | { type: 'select'; index: number | null };

const start = (kind: Kind): State => ({ kind, past: [], now: { ...EMPTY_OUTLINE, on: [] }, future: [], selected: null, tag: '' });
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

/** One outline of this window. It is not part of the project until it can be saved. */
export function useOutline(kind: Kind) {
  const [state, act] = useReducer(reduce, kind, start);
  const { now, selected } = state;
  const done = now.closed;
  const outline = useMemo<Outline>(
    () => ({ points: now.points, corners: now.corners, closed: done && kind === 'side' }),
    [now, done, kind],
  );
  const line = useMemo(() => (kind === 'side' ? curve(outline) : halfWidths(outline)), [outline, kind]);
  const wrong = useMemo(
    () => (kind === 'side' ? problem(outline, line) : planProblem(outline, done)),
    [outline, line, kind, done],
  );
  const past = useMemo(() => (wrong ? [] : bulges(outline, kind)), [outline, wrong, kind]);
  return {
    kind,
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
