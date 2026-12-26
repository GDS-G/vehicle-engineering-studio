// A vehicle outline as a person traces it: a few points and which of them are corners. Everything
// here is plain arithmetic. The curve follows src/ves/generators/curves.py, which decides.
import type { OutlineData } from './api';
import { flatten, raise, type Drawing, type FixedView, type Point } from './drawing';

/** Millimetres in the project's own frame: X and Z from the side, X and Y in the plan, Y and Z from front and rear. */
export type Outline = { points: Point[]; corners: number[]; closed: boolean };
/**
 * The side outline is one closed line. The plan outline is the left half of the body from nose to
 * tail: one half width for each X. The front and the rear outline are the left half as well, from the lower edge of the
 * side to the middle of the roof. The right half is always the mirror image. An opening is one closed line
 * in any plane, and a panel line is the gap between two parts of the body, open or closed. The project may have many
 * of both. From the front, the rear and above, a panel line lies on the left half as well.
 */
export type Kind = Body | 'opening' | 'panel';
/** The outlines of the whole body. A project has one for each plane. */
export type Body = 'side' | 'plan' | 'front' | 'rear';
export const BODY_NAMES: Record<Body, string> = {
  side: 'Side outline',
  plan: 'Plan outline',
  front: 'Front outline',
  rear: 'Rear outline',
};
/** Whether an outline is the left half of the body, with two ends. */
export const isHalf = (kind: Kind) => kind === 'plan' || kind === 'front' || kind === 'rear';
/** The lines that a person adds and names. */
export type Extra = Extract<Kind, 'opening' | 'panel'>;
export const isExtra = (kind: Kind): kind is Extra => kind === 'opening' || kind === 'panel';
/** The part of the body that a panel line belongs to. */
export type Part = NonNullable<OutlineData['panel']>;
/** The planes that outlines lie in. Left and right show the same one, and so do top and under. */
export type Plane = OutlineData['view'];
export const planeOf = (view: FixedView): Plane =>
  view === 'left' || view === 'right' ? 'side' : view === 'top' || view === 'under' ? 'plan' : view;
/** What the two numbers of a point are, by plane. */
export const AXES: Record<Plane, readonly ['X' | 'Y', 'Y' | 'Z']> = {
  side: ['X', 'Z'],
  plan: ['X', 'Y'],
  front: ['Y', 'Z'],
  rear: ['Y', 'Z'],
};

export const EMPTY_OUTLINE: Outline = { points: [], corners: [], closed: false };
export const MOST_POINTS = 500;
const MOST_CORNERS = 200;
const tooSharp = ({ corners }: Outline): Problem | null =>
  corners.length > MOST_CORNERS ? { text: `More than ${MOST_CORNERS} corners. Untick some of them.` } : null;
/** Straight pieces between two points of a smooth line. A few far points need more of them. */
const fineness = (points: Point[]) => Math.min(Math.max(Math.ceil(800 / points.length), 8), 32);
/** Closer neighbours are refused, as in the generator. */
const APART = 0.01;

/** Millimetres right and up in the view to the outline's own two numbers, and back. */
export function toFlat(view: FixedView, at: Point): Point {
  const [x, y, z] = raise(view, at);
  const plane = planeOf(view);
  return plane === 'side' ? [x, z] : plane === 'plan' ? [x, y] : [y, z];
}
export function fromFlat(view: FixedView, [a, b]: Point): Point {
  const plane = planeOf(view);
  return flatten(view, plane === 'side' ? [a, 0, b] : plane === 'plan' ? [a, b, 0] : [0, a, b]);
}

const apart = (a: Point, b: Point) => Math.hypot(b[0] - a[0], b[1] - a[1]);

/** The first point whose next neighbour is in the same place. */
function samePlace(points: Point[], closed: boolean): number | null {
  const n = points.length;
  const i = points.findIndex((p, k) => n > 1 && (closed || k < n - 1) && apart(p, points[(k + 1) % n]) < APART);
  return i < 0 ? null : i;
}

/** Close-set points on a smooth curve through the given points. */
export function chords(points: Point[], parts = 8): Point[] {
  if (points.length < 3) return points;
  const at = [0];
  for (let k = 1; k < points.length; k++) at.push(at[k - 1] + apart(points[k - 1], points[k]));
  const last = points.length - 1;
  const [xs, ys] = [0, 1].map((axis) => {
    const v = points.map((p) => p[axis]);
    const rise = v.slice(1).map((next, k) => (next - v[k]) / (at[k + 1] - at[k]));
    const slopes = v.map((_, k) => {
      if (k === 0 || k === last) return 0;
      const [h0, h1] = [at[k] - at[k - 1], at[k + 1] - at[k]];
      return (rise[k - 1] * h1 + rise[k] * h0) / (h0 + h1);
    });
    const [second, before] = [slopes[1], slopes[last - 1]];
    slopes[0] = 2 * rise[0] - second;
    slopes[last] = 2 * rise[last - 1] - before;
    const column: number[] = [];
    for (let k = 0; k < last; k++) {
      const h = at[k + 1] - at[k];
      for (let part = 0; part < parts; part++) {
        const t = part / parts;
        column.push(
          (1 + 2 * t) * (1 - t) ** 2 * v[k] +
            t * (1 - t) ** 2 * h * slopes[k] +
            t * t * (3 - 2 * t) * v[k + 1] +
            t * t * (t - 1) * h * slopes[k + 1],
        );
      }
    }
    return [...column, v[last]];
  });
  return xs.map((x, i) => [x, ys[i]]);
}

const straight = (a: Point, b: Point, parts: number) =>
  Array.from({ length: parts + 1 }, (_, i): Point => {
    const t = i / parts;
    return i === parts ? b : [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
  });

/** The line from each point to the next one: smooth between corners, with a break at each corner. */
export function pieces({ points, corners, closed }: Outline, parts = fineness(points)): Point[][] {
  const n = points.length;
  if (n < 2) return [];
  if (samePlace(points, closed) !== null) {
    // A smooth curve needs a distance between its points.
    return points.slice(closed ? 0 : 1).map((p, i) => (closed ? [p, points[(i + 1) % n]] : [points[i], p]));
  }
  const found: Point[][] = [];
  const run = (indexes: number[], from = 0, to = indexes.length - 1) => {
    const line = chords(indexes.map((i) => points[i]), parts);
    for (let k = from; k < to; k++) {
      found[indexes[k]] = line.length < 3 ? straight(line[0], line[1], parts) : line.slice(k * parts, (k + 1) * parts + 1);
    }
  };
  const count = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, k) => (from + k) % n);
  if (!closed) {
    const breaks = [0, ...corners.filter((c) => c > 0 && c < n - 1), n - 1];
    breaks.slice(1).forEach((end, k) => run(count(breaks[k], end)));
  } else if (corners.length) {
    corners.forEach((c, k) => run(count(c, corners[k + 1] ?? corners[0] + n)));
  } else {
    // Two neighbours are repeated on each side, so the line has no kink where it starts.
    run(Array.from({ length: n + 5 }, (_, i) => (i - 2 + 2 * n) % n), 2, 2 + n);
  }
  return found;
}

/** The whole line. A closed one ends where it starts. */
export function curve(outline: Outline, parts?: number): Point[] {
  const all = pieces(outline, parts);
  return all.length ? [all[0][0], ...all.flatMap((piece) => piece.slice(1))] : outline.points;
}

/** Where a line first crosses or touches itself. A closed line repeats its first point at the end. */
export function crossing(line: Point[], closed: boolean): Point | null {
  const edges = line.slice(1).map((b, i) => {
    const a = line[i];
    return { i, a, b, x0: Math.min(a[0], b[0]), x1: Math.max(a[0], b[0]), y0: Math.min(a[1], b[1]), y1: Math.max(a[1], b[1]) };
  });
  const side = (a: Point, b: Point, c: Point) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  let active: typeof edges = [];
  for (const e of [...edges].sort((p, q) => p.x0 - q.x0)) {
    active = active.filter((o) => o.x1 >= e.x0);
    for (const o of active) {
      if (o.y0 > e.y1 || o.y1 < e.y0) continue;
      const gap = Math.abs(e.i - o.i);
      if (gap === 1 || (closed && gap === edges.length - 1)) continue;
      if (side(e.a, e.b, o.a) * side(e.a, e.b, o.b) <= 0 && side(o.a, o.b, e.a) * side(o.a, o.b, e.b) <= 0) return e.a;
    }
    active.push(e);
  }
  return null;
}

export type Problem = { text: string; at?: Point };

/** Which number of a point is measured from the centre plane, or null from the side. */
export const acrossOf = (plane: Plane): 0 | 1 | null => (plane === 'side' ? null : plane === 'plan' ? 1 : 0);

/** Why a panel line cannot be used yet, or null. It may stay open, so the person says when it is finished. */
export function panelProblem(outline: Outline, line: Point[], plane: Plane, done: boolean): Problem | null {
  const axis = acrossOf(plane);
  if (axis !== null) {
    const right = outline.points.findIndex((p) => p[axis] < 0);
    if (right >= 0) {
      return { text: `Point ${right + 1} is on the right half. Trace the left half only.`, at: outline.points[right] };
    }
    const at = line.find((p) => p[axis] < -ACROSS);
    if (at) return { text: 'The smooth line crosses the middle of the vehicle. Add a point there or mark a corner.', at };
  }
  const wrong = problem(outline, line, plane);
  return wrong && wrong.text !== OPEN ? wrong : done ? null : { text: 'The line is not finished yet.' };
}
const OPEN = 'The line is not closed yet.';

/** Why the outline from the front or the rear cannot be used yet, or null. */
export function endProblem(outline: Outline, line: Point[], done: boolean): Problem | null {
  const wrong = panelProblem(outline, line, 'front', true);
  if (wrong || !done) return wrong ?? { text: 'The line is not finished yet.' };
  const last = outline.points[outline.points.length - 1];
  return outline.points[0][1] === last[1]
    ? { text: 'Both ends are at the same height. The line goes from the lower edge of the side up to the roof.', at: last }
    : null;
}
/** Rising less than this share of its way outward, or only by some millimetres, a line still runs along the underside. */
const [RISE, FLAT] = [1 / 8, 5];
/**
 * How much flat or gently rising underside a line from the front or the rear begins with. The generator leaves out the
 * body of some vehicles from about 130 mm on.
 */
export function underside(line: Point[]): number {
  const [first, last] = [line[0], line[line.length - 1]];
  const low = first[1] < last[1] ? first : last;
  return Math.max(...line.map(([y, z]) => (z - low[1] <= Math.max(FLAT, (y - low[0]) * RISE) ? y - low[0] : 0)));
}
/** How far beside the middle the upper end of an outline from the front or the rear lies. */
export function topBeside({ points }: Outline): number {
  const [first, last] = [points[0], points[points.length - 1]];
  return (first[1] > last[1] ? first : last)[0];
}

/** Why a closed outline cannot be used yet, or null. */
export function problem(outline: Outline, line: Point[], plane: Plane = 'side'): Problem | null {
  const { points, closed } = outline;
  const same = samePlace(points, closed);
  if (same !== null) {
    const next = (same + 1) % points.length;
    return { text: `Points ${same + 1} and ${next + 1} are in the same place.`, at: points[same] };
  }
  const at = crossing(line, closed);
  const [a, b] = AXES[plane];
  if (at) return { text: `The line crosses itself near ${a} ${Math.round(at[0])}, ${b} ${Math.round(at[1])}.`, at };
  return tooSharp(outline) ?? (closed ? null : { text: OPEN });
}

/** Limits of the generator for a plan outline, in millimetres. */
const [PAST_POINTS, ACROSS] = [100, 10];
/** 1 if the plan outline runs from nose to tail, -1 if from tail to nose. */
const rearward = (points: Point[]) => (points[0][0] >= points[points.length - 1][0] ? 1 : -1);

/** The smooth line of a plan outline, cut so that each X has one half width, as in the generator. */
export function halfWidths(outline: Outline, parts?: number): Point[] {
  const { points } = outline;
  if (points.length < 2) return points;
  // What is cut depends on the direction, and the generator always goes from nose to tail.
  if (rearward(points) < 0) return halfWidths(inOrder('plan', outline), parts).reverse();
  const kept = [points[0]];
  pieces(outline, parts).forEach((piece, i) => {
    const end = points[i + 1];
    for (const [x, y] of piece.slice(1, -1)) {
      if (end[0] < x && x < kept[kept.length - 1][0]) kept.push([x, Math.max(y, 0)]);
    }
    kept.push(end);
  });
  return kept;
}

/** Why the plan outline cannot be used yet, or null. */
export function planProblem(outline: Outline, done: boolean): Problem | null {
  const { points } = outline;
  const same = samePlace(points, false);
  if (same !== null) return { text: `Points ${same + 1} and ${same + 2} are in the same place.`, at: points[same] };
  const right = points.findIndex(([, y]) => y < 0);
  if (right >= 0) {
    return { text: `Point ${right + 1} is on the right half. Trace the left half only.`, at: points[right] };
  }
  if (points.length > 1) {
    const way = rearward(points);
    const back = points.findIndex(([x], i) => i > 0 && x * way >= points[i - 1][0] * way);
    if (back > 0) {
      return {
        text: `The line turns back at point ${back + 1}. Each place along the vehicle has one width.`,
        at: points[back],
      };
    }
    const all = pieces(outline, 8); // The generator checks these places.
    for (const [i, piece] of all.entries()) {
      const [front, rear] = [points[i][0], points[i + 1][0]].sort((a, b) => b - a);
      const past = piece.find(([x]) => Math.max(x - front, rear - x) > PAST_POINTS);
      const across = piece.find(([, y]) => y < -ACROSS);
      const at = past ?? across;
      if (at) {
        const what = past ? 'swings far past its points' : 'crosses the middle of the vehicle';
        return { text: `The smooth line ${what} after point ${i + 1}. Add a point there or mark a corner.`, at };
      }
    }
  }
  return tooSharp(outline) ?? (done ? null : { text: 'The line is not finished yet.' });
}

/** A place on the line about halfway from a point to the next one. */
export function halfway(outline: Outline, after: number): Point {
  const piece = pieces(outline)[after];
  if (piece.length > 2) return piece[piece.length >> 1];
  return [(piece[0][0] + piece[1][0]) / 2, (piece[0][1] + piece[1][1]) / 2];
}

/** The nearest place on the line, and the point that its piece starts from. */
export function nearest(outline: Outline, to: Point): { after: number; at: Point; gap: number } | null {
  let best: { after: number; at: Point; gap: number } | null = null;
  pieces(outline).forEach((piece, after) => {
    for (let k = 1; k < piece.length; k++) {
      const [a, b] = [piece[k - 1], piece[k]];
      const [dx, dy] = [b[0] - a[0], b[1] - a[1]];
      const size = dx * dx + dy * dy;
      const t = size ? Math.min(Math.max(((to[0] - a[0]) * dx + (to[1] - a[1]) * dy) / size, 0), 1) : 0;
      const at: Point = [a[0] + t * dx, a[1] + t * dy];
      const gap = apart(to, at);
      if (!best || gap < best.gap) best = { after, at, gap };
    }
  });
  return best;
}

export type Bulge = { side: 'nose' | 'tail' | 'top' | 'bottom' | 'widest place'; by: number; after: number; at: Point };
/** Less than this past the outermost point is not worth a remark, in millimetres. */
const SLIGHT = 2;

/** Where the smooth line goes past the outermost point, so nobody has said how far the body really goes. */
export function bulges(outline: Outline, kind: Kind = 'side'): Bulge[] {
  if (isExtra(kind) || (kind === 'side' && !outline.closed)) return [];
  const all = pieces(outline);
  const sides = [['nose', 0, 1], ['tail', 0, -1], ['top', 1, 1], ['bottom', 1, -1]] as const;
  // The line of a plan outline is cut at its ends, so only its width can be too large.
  const half = kind === 'plan' ? ([['widest place', 1, 1]] as const) : ([['widest place', 0, 1], sides[2], sides[3]] as const);
  return (kind === 'side' ? sides : half).flatMap(([side, axis, sign]) => {
    const edge = Math.max(...outline.points.map((p) => p[axis] * sign));
    let far: Bulge | null = null;
    all.forEach((piece, after) => {
      for (const at of piece) {
        const by = at[axis] * sign - edge;
        if (by > (far?.by ?? SLIGHT)) far = { side, by, after, at };
      }
    });
    return far ? [far] : [];
  });
}

export function insertPoint(outline: Outline, index: number, at: Point): Outline {
  const points = [...outline.points];
  points.splice(index, 0, at);
  return { ...outline, points, corners: outline.corners.map((c) => (c >= index ? c + 1 : c)) };
}
export function removePoint(outline: Outline, index: number): Outline {
  const points = outline.points.filter((_, i) => i !== index);
  const corners = outline.corners.filter((c) => c !== index).map((c) => (c > index ? c - 1 : c));
  return { points, corners, closed: outline.closed && points.length > 2 };
}
export const movePoint = (outline: Outline, index: number, at: Point): Outline => ({
  ...outline,
  points: outline.points.map((p, i) => (i === index ? at : p)),
});
export function toggleCorner(outline: Outline, index: number): Outline {
  const { corners } = outline;
  const next = corners.includes(index) ? corners.filter((c) => c !== index) : [...corners, index];
  return { ...outline, corners: next.sort((a, b) => a - b) };
}

/** How a picture lay when a point was placed on it. The size in pixels is missing in outlines from before schema 1.6. */
export type Basis = { view: FixedView; size?: [number, number] } & Pick<Drawing, 'sha256' | 'turns' | 'scale' | 'at'>;
export const basisOf = (view: FixedView, d: Drawing): Basis => ({
  view,
  sha256: d.sha256,
  turns: d.turns,
  scale: d.scale,
  at: d.at,
  size: [d.width, d.height],
});
/** The same picture, but scaled, turned or moved since. */
export const outdated = (was: Basis | null, now: Basis) =>
  was !== null &&
  was.view === now.view &&
  was.sha256 === now.sha256 &&
  (was.turns !== now.turns || was.scale !== now.scale || was.at[0] !== now.at[0] || was.at[1] !== now.at[1]);

/** Keep a point on the same spot of the picture after the picture was scaled, turned or moved. */
export function follow(point: Point, from: Basis, to: Basis): Point {
  const quarter = (to.turns - from.turns + 4) % 4;
  const [c, s] = [[1, 0, -1, 0][quarter], [0, 1, 0, -1][quarter]];
  const k = to.scale / from.scale;
  const [r, u] = fromFlat(from.view, point);
  const [a, b] = [(r - from.at[0]) * k, (u - from.at[1]) * k];
  return toFlat(to.view, [to.at[0] + a * c - b * s, to.at[1] + a * s + b * c]);
}

/**
 * Length, and height above the ground or full width. From the front and the rear it is the full width and the height.
 * The line of a half outline is half of the width. A line that a person adds has its own two sizes.
 */
export function lineSize(kind: Kind, line: Point[]): [number, number] {
  const reach = (axis: 0 | 1, sign: 1 | -1) => line.reduce((m, p) => Math.max(m, p[axis] * sign), -Infinity);
  if (kind === 'front' || kind === 'rear') return [2 * reach(0, 1), reach(1, 1)];
  return [reach(0, 1) + reach(0, -1), isExtra(kind) ? reach(1, 1) + reach(1, -1) : reach(1, 1) * (kind === 'plan' ? 2 : 1)];
}

/** The outlines of a kind. The studio edits one silhouette for each plane, and every opening and panel line. */
export const storedOutlines = (all: OutlineData[] | undefined, kind: Kind) =>
  (all ?? []).filter((o) => (isExtra(kind) ? o.use === kind : o.use === 'silhouette' && o.view === kind));

/** This near the centre plane, a half opening ends on it, as in the generator. */
const ON_CENTRE = 10;
/** How far an opening goes to its own side of the centre plane, and how far past it to the other (below 0: not at all). */
function reaches(plane: Plane, points: Point[]): { own: number; other: number; sign: 1 | -1 } {
  const across = points.map((p) => p[acrossOf(plane)!]);
  const [low, high] = [Math.min(...across), Math.max(...across)];
  return high >= -low ? { own: high, other: -low, sign: 1 } : { own: -low, other: high, sign: -1 };
}
/**
 * Whether an opening stands for its mirror image as well: 'apart' from the centre plane, or as the 'half' of one
 * opening that ends on it. An opening from the side always goes through both sides and needs no mirror.
 */
export function mirrored(plane: Plane, points: Point[]): 'apart' | 'half' | null {
  if (plane === 'side' || !points.length) return null;
  const { own, other } = reaches(plane, points);
  if (other < -ON_CENTRE) return 'apart';
  // A small opening in the middle also goes only a little to the other side.
  return other <= 0 || (other <= ON_CENTRE && own > 3 * ON_CENTRE) ? 'half' : null;
}
/**
 * The point furthest past the middle, if an opening looks like a half but goes too far for one. A build takes it for a
 * whole opening with two different sides, and makes it too narrow.
 */
export function pastMiddle(plane: Plane, points: Point[]): { index: number; by: number } | null {
  if (plane === 'side' || !points.length) return null;
  const { own, other, sign } = reaches(plane, points);
  if (other <= ON_CENTRE || own <= 3 * other) return null;
  return { index: points.findIndex((p) => p[acrossOf(plane)!] === -other * sign), by: other };
}
/** Whether a line is drawn with its mirror image. */
export const hasTwin = (kind: Kind, plane: Plane, line: Point[]) =>
  isHalf(kind) || (kind === 'panel' ? plane !== 'side' : kind === 'opening' && mirrored(plane, line) !== null);
/** The other half of a line in the plan, the front or the rear. */
export const mirror = (plane: Plane, line: Point[]) =>
  line.map(([a, b]): Point => (plane === 'plan' ? [a, -b] : [-a, b]));

/** Names as the project takes them. */
const NAME = /^[a-z0-9]+(?:[-_.][a-z0-9]+)*$/;
export const nameProblem = (name: string, taken: string[]): string | null =>
  !name
    ? 'Give the line a name.'
    : !NAME.test(name) || name.length > 96
      ? 'Use small letters and numbers, with a hyphen between words.'
      : taken.includes(name)
        ? 'Another outline has this name.'
        : null;
export function freeName(start: string, taken: Iterable<string>): string {
  const all = new Set(taken);
  let name = start;
  for (let n = 2; all.has(name); n++) name = `${start}-${n}`;
  return name;
}

/** Points and corners in the order that the project keeps: a plan outline runs from nose to tail, one from the front or the rear upward. */
export function inOrder<T extends Pick<Outline, 'points' | 'corners'>>(kind: Kind, line: T): T {
  const last = line.points.length - 1;
  if (!isHalf(kind) || last < 1) return line;
  if (kind === 'plan' ? rearward(line.points) > 0 : line.points[0][1] <= line.points[last][1]) return line;
  return { ...line, points: [...line.points].reverse(), corners: line.corners.map((c) => last - c).reverse() };
}

/** How far a picture looks down, or up if it is below zero, and how far off that may be. Null is not known, never zero. */
export type Tilt = { sha256: string; view: FixedView; degrees: number; error: number | null };
export const tiltFrom = (d: OutlineData['drawing']): Tilt | null =>
  d && d.tilt_degrees != null ? { sha256: d.sha256, view: d.view, degrees: d.tilt_degrees, error: d.tilt_error_degrees ?? null } : null;

/** Where the drawing lay, if all points that came from a drawing agree on it. */
function drawingOf(on: (Basis | null)[], tilt: Tilt | null): OutlineData['drawing'] {
  const [first, ...rest] = on.filter((b) => b !== null);
  if (!first || rest.some((b) => b.view !== first.view || b.sha256 !== first.sha256 || outdated(b, first))) return null;
  const size = [first, ...rest].find((b) => b.size)?.size;
  // The tilt belongs to the picture that it was given for.
  const own = tilt?.sha256 === first.sha256 && tilt.view === first.view ? tilt : null;
  return {
    sha256: first.sha256,
    view: first.view,
    mm_per_pixel: first.scale,
    position_mm: [first.at[0], first.at[1]],
    quarter_turns: first.turns,
    ...(size && { size_px: size }),
    ...(own && { tilt_degrees: own.degrees }),
    ...(own && own.error !== null && { tilt_error_degrees: own.error }),
  };
}
export const basisFrom = (d: OutlineData['drawing']): Basis | null =>
  d && { view: d.view, sha256: d.sha256, scale: d.mm_per_pixel, at: d.position_mm, turns: d.quarter_turns, ...(d.size_px && { size: d.size_px }) };

/** `closed` tells whether a panel line is a ring. For the others the kind says it. */
type Traced = Pick<Outline, 'points' | 'corners'> & {
  closed?: boolean;
  on: (Basis | null)[];
  tilt?: Tilt | null;
  panel?: Part | null;
};
type Shape = Pick<OutlineData, 'points' | 'corners' | 'drawing' | 'closed' | 'panel'>;
/** What a person changes in an outline, as the project keeps it. */
export const shapeOf = (kind: Kind, line: Traced): Shape => {
  const { points, corners } = inOrder(kind, line);
  return {
    points,
    corners,
    closed: kind === 'panel' ? Boolean(line.closed) : !isHalf(kind),
    drawing: drawingOf(line.on, line.tilt ?? null),
    ...(kind === 'panel' && line.panel && { panel: line.panel }),
  };
};
const sameLine = (a: Shape, b: Shape) => JSON.stringify([a.points, a.corners, a.closed]) === JSON.stringify([b.points, b.corners, b.closed]);
export function sameShape(a: Shape, b: Shape): boolean {
  const [one, two] = [a, b].map(({ panel, drawing: d }) =>
    JSON.stringify([
      panel ?? null,
      d && [d.sha256, d.view, d.mm_per_pixel, d.position_mm, d.quarter_turns, d.size_px ?? null, d.tilt_degrees ?? null, d.tilt_error_degrees ?? null],
    ]),
  );
  return one === two && sameLine(a, b);
}

/** A finished outline as the project stores it. It replaces `old`, or is new. */
export function toStored(
  kind: Kind,
  line: Traced,
  old: OutlineData | null,
  all: OutlineData[] | undefined,
  id: string,
  /** Of an opening or a panel line. */
  own?: { plane: Plane; name: string },
): OutlineData {
  const shape = shapeOf(kind, line);
  return {
    outline_id: old?.outline_id ?? id,
    slug: own?.name ?? old?.slug ?? freeName(`${kind}-outline`, (all ?? []).map((o) => o.slug)),
    view: isExtra(kind) ? own!.plane : kind,
    use: isExtra(kind) ? kind : 'silhouette',
    x: null,
    ...shape,
    // Nobody has measured a changed line as it is now.
    accuracy_mm: old && sameLine(old, shape) ? old.accuracy_mm : null,
    provenance: old?.provenance ?? 'Traced in the desktop studio.',
  };
}
