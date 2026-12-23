import { expect, it } from 'vitest';
import type { Drawing, Point } from './drawing';
import {
  basisOf,
  bulges,
  chords,
  crossing,
  curve,
  follow,
  fromSide,
  halfway,
  insertPoint,
  nearest,
  outdated,
  pieces,
  problem,
  removePoint,
  toggleCorner,
  toSide,
  type Outline,
} from './outline';

const shape: Point[] = [[0, 0], [100, 40], [260, 30], [300, -120], [120, -200]];
const outline = (points: Point[], corners: number[] = [], closed = true): Outline => ({ points, corners, closed });
const gap = (p: Point, line: Point[]) =>
  Math.min(
    ...line.slice(1).map((b, i) => {
      const a = line[i];
      const [dx, dy] = [b[0] - a[0], b[1] - a[1]];
      const t = Math.min(Math.max(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1), 0), 1);
      return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
    }),
  );
/** Largest distance from close-set places on the true shape to the line. */
const worst = (truth: Point[], line: Point[]) => Math.max(...truth.map((p) => gap(p, line)));
const same = (a: Point[], b: Point[]) => {
  expect(a.length).toBe(b.length);
  a.forEach((p, i) => p.forEach((v, k) => expect(v).toBeCloseTo(b[i][k], 6)));
};

it('draws the same curve as the generator', () => {
  // Written by chords(points, 4) in src/ves/generators/curves.py, open and wrapped.
  same(chords(shape, 4), [
    [0, 0], [24.43537758, 13.52012299], [49.247170106, 24.69349732], [74.43537758, 33.52012299], [100, 40],
    [141.888382061, 46.799815448], [186.703593106, 49.400983627], [228.167007597, 44.801659993], [260, 30],
    [281.709140492, 0.411035585], [297.087808065, -41.161608483], [303.922571606, -84.65344831], [300, -120],
    [279.196528711, -151.568663153], [242.262038282, -175.424884205], [189.196528711, -191.568663153], [120, -200],
  ]);
  same(curve(outline(shape), 4), [
    [0, 0], [17.954874983, 13.20580978], [43.486723354, 24.4141078], [72.275210048, 33.41535192], [100, 40],
    [141.888382061, 46.799815448], [186.703593106, 49.400983627], [228.167007597, 44.801659993], [260, 30],
    [281.709140492, 0.411035585], [297.087808065, -41.161608483], [303.922571606, -84.65344831], [300, -120],
    [271.459274995, -154.018543447], [221.629361706, -181.957898322], [165.984767564, -198.918304035], [120, -200],
    [72.107035597, -168.833936573], [24.908632613, -110.277809297], [-4.744086678, -46.582777372], [0, 0],
  ]);
});

it('stays close to known shapes, and a wrong point shows', () => {
  const ellipse = (t: number): Point => [2100 * Math.cos(t), 700 + 600 * Math.sin(t)];
  const ring = (n: number) => Array.from({ length: n }, (_, i) => ellipse((2 * Math.PI * i) / n));
  const truth = ring(720);
  expect(worst(truth, curve(outline(ring(24))))).toBeLessThan(4.5);
  expect(worst(truth, curve(outline(ring(48))))).toBeLessThan(1);
  expect(worst(truth, curve(outline(ring(12))))).toBeLessThan(25);
  const moved = ring(24).map((p, i): Point => (i === 5 ? [p[0], p[1] + 10] : p));
  expect(worst(truth, curve(outline(moved)))).toBeGreaterThan(8);
  // Halfway is halfway for any number of points.
  for (let n = 3; n < 60; n++) {
    const half = halfway(outline(ring(n)), 0);
    const [a, b] = [0, 1].map((i) => Math.hypot(ring(n)[i][0] - half[0], ring(n)[i][1] - half[1]));
    expect(Math.min(a, b) / Math.max(a, b), `${n} points`).toBeGreaterThan(0.6);
  }
  // Starting anywhere else gives the same line.
  const turned = [...ring(24).slice(7), ...ring(24).slice(0, 7)];
  expect(worst(curve(outline(turned)), curve(outline(ring(24))))).toBeLessThan(1e-6);
});

it('breaks only at corners', () => {
  const box: Point[] = [[0, 0], [500, 0], [1000, 0], [1000, 400], [0, 400]];
  const truth = Array.from({ length: 101 }, (_, i): Point => [i * 10, 0]);
  expect(worst(truth, curve(outline(box, [0, 2, 3, 4])))).toBeLessThan(1e-9);
  expect(worst(truth, curve(outline(box)))).toBeGreaterThan(10);
  // One corner: the line leaves and meets it with a kink, and still passes every point.
  const one = curve(outline(box, [2]));
  box.forEach((p) => expect(gap(p, one)).toBeLessThan(1e-9));
  expect(one[0]).toEqual(one.at(-1));
  for (const corners of [[], [2], [0, 3]]) {
    for (const closed of [true, false]) {
      const all = pieces(outline(box, corners, closed));
      expect(all.length).toBe(closed ? 5 : 4);
      all.forEach((piece, i) => {
        expect(gap(box[i], [piece[0], piece[0]])).toBeLessThan(1e-9);
        expect(gap(box[(i + 1) % 5], [piece.at(-1)!, piece.at(-1)!])).toBeLessThan(1e-9);
      });
    }
  }
});

it('names what is wrong', () => {
  const check = (o: Outline) => problem(o, curve(o))?.text ?? null;
  const box: Point[] = [[0, 0], [1000, 0], [1000, 400], [0, 400]];
  expect(check(outline(box, [0, 1, 2, 3]))).toBeNull();
  expect(check(outline(box, [], false))).toBe('The line is not closed yet.');
  expect(check(outline([box[0], box[2], box[1], box[3]], [0, 1, 2, 3]))).toMatch(/^The line crosses itself near X /);
  expect(check(outline([...box, [0, 0]]))).toBe('Points 5 and 1 are in the same place.');
  expect(check(outline([box[0], box[0], box[1]], [], false))).toBe('Points 1 and 2 are in the same place.');
  expect(crossing([[0, 0], [10, 0], [10, 10], [5, -5]], false)).not.toBeNull();
});

it('keeps corners on their points when points come and go', () => {
  const start = outline(shape, [1, 3]);
  const more = insertPoint(start, 2, [180, 45]);
  expect(more.corners).toEqual([1, 4]);
  expect(more.points[4]).toEqual(shape[3]);
  expect(removePoint(more, 2)).toEqual(start);
  expect(removePoint(start, 1).corners).toEqual([2]);
  expect(removePoint(outline(shape.slice(0, 3)), 0).closed).toBe(false);
  expect(toggleCorner(toggleCorner(start, 0), 3).corners).toEqual([0, 1]);
  const spot = nearest(start, [190, 60])!;
  expect(spot.after).toBe(1);
  expect(gap(spot.at, curve(start))).toBeLessThan(1e-6);
});

it('reads both side views into one frame, and follows a corrected drawing', () => {
  expect(toSide('left', [1300, 320])).toEqual([-1300, 320]);
  expect(toSide('right', [1300, 320])).toEqual([1300, 320]);
  expect(fromSide('left', toSide('left', [12, 34]))).toEqual([12, 34]);
  const sheet = { width: 400, height: 200, turns: 0, scale: 2, at: [100, 50] } as Drawing;
  const from = basisOf('left', sheet);
  const pixel = toSide('left', [100 + 2 * 30, 50 + 2 * 10]); // 30 right and 10 up of the middle.
  const to = basisOf('left', { ...sheet, turns: 1, scale: 3, at: [0, 0] });
  const [x, z] = fromSide('left', follow(pixel, from, to));
  expect([x, z]).toEqual([-30, 90]); // Turned left, up points left and right points up.
  expect(outdated(from, to)).toBe(true);
  expect(outdated(from, { ...from })).toBe(false);
  expect(outdated({ ...from, view: 'right' }, to)).toBe(false); // The other view has its own drawing.
  expect(outdated(null, to)).toBe(false);
});

it('says where the smooth line goes past the outermost point', () => {
  // An invented rounded box, 4200 by 1200 mm.
  const round = (v: number) => Math.sign(v) * Math.sqrt(Math.abs(v));
  const box = (n: number, shift: number) =>
    Array.from({ length: n }, (_, i): Point => {
      const t = (2 * Math.PI * (i + shift)) / n;
      return [2100 * round(Math.cos(t)), 600 * round(Math.sin(t))];
    });
  const start = outline(box(12, 0.5));
  const found = bulges(start);
  expect(found.map((b) => b.side)).toEqual(['nose', 'tail', 'top', 'bottom']);
  expect(found[0].by).toBeCloseTo(found[0].at[0] - Math.max(...start.points.map((p) => p[0])), 9);
  // A point on the true nose ends the doubt there, and only there.
  const fixed = insertPoint(start, found[0].after + 1, [2100, 0]);
  expect(bulges(fixed).map((b) => b.side)).toEqual(['tail', 'top', 'bottom']);
  // Nothing to say about straight sides or an open line.
  const square: Point[] = [[0, 0], [1000, 0], [1000, 400], [0, 400]];
  expect(bulges(outline(square, [0, 1, 2, 3]))).toEqual([]);
  expect(bulges(outline(box(12, 0.5), [], false))).toEqual([]);
});
