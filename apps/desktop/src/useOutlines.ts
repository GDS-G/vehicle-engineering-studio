import { useMemo, useReducer } from 'react';
import type { Point } from './drawing';
import {
  bulges,
  curve,
  EMPTY_OUTLINE,
  follow,
  insertPoint,
  MOST_POINTS,
  movePoint,
  nearest,
  problem,
  removePoint,
  toggleCorner,
  type Basis,
  type Outline,
} from './outline';

/** The outline, and how the picture lay under it. Undo brings back both. */
type Step = Outline & { on: Basis | null };
type State = {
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
  | { type: 'move'; index: number; at: Point; tag: string }
  | { type: 'settle' }
  | { type: 'remove' | 'corner'; index: number }
  | { type: 'close' | 'clear' | 'undo' | 'redo' }
  | { type: 'follow'; to: Basis }
  | { type: 'select'; index: number | null };

const START: State = { past: [], now: { ...EMPTY_OUTLINE, on: null }, future: [], selected: null, tag: '' };
const UNDO_STEPS = 200;

function reduce(state: State, action: Action): State {
  const { past, now, future, selected } = state;
  const step = (next: Partial<Step>, select: number | null = selected, tag = ''): State => ({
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
      return step({ points: [...now.points, action.at], on: now.on ?? action.on }, now.points.length);
    case 'insert':
      return full ? state : step(insertPoint(now, action.index, action.at), action.index);
    case 'move':
      return step(movePoint(now, action.index, action.at), action.index, action.tag);
    case 'settle':
      return { ...state, tag: '' };
    case 'remove': {
      const left = removePoint(now, action.index);
      const next = left.points.length ? Math.min(action.index, left.points.length - 1) : null;
      return step(left.points.length ? left : { ...left, on: null }, next);
    }
    case 'corner':
      return step(toggleCorner(now, action.index));
    case 'close':
      return now.closed || now.points.length < 3 ? state : step({ closed: true }, null);
    case 'clear':
      return now.points.length ? step({ ...EMPTY_OUTLINE, on: null }, null) : state;
    case 'follow':
      return now.on ? step({ ...follow(now, now.on, action.to), on: action.to }) : state;
    case 'select':
      return { ...state, selected: action.index, tag: '' };
    case 'undo':
    case 'redo': {
      const undo = action.type === 'undo';
      const next = undo ? past.at(-1) : future[0];
      if (!next) return state;
      return {
        past: undo ? past.slice(0, -1) : [...past, now],
        now: next,
        future: undo ? [now, ...future] : future.slice(1),
        selected: selected !== null && selected < next.points.length ? selected : null,
        tag: '',
      };
    }
  }
}

/** The side outline of this window. It is not part of the project until it can be saved. */
export function useOutline() {
  const [state, act] = useReducer(reduce, START);
  const { now, selected } = state;
  const line = useMemo(() => curve(now), [now]);
  const wrong = useMemo(() => problem(now, line), [now, line]);
  const past = useMemo(() => (wrong ? [] : bulges(now)), [now, wrong]);
  return {
    outline: now,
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
    nearest: (to: Point) => nearest(now, to),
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
