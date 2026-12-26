import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import type { Drawing, Point } from './drawing';
import {
  basisFrom,
  basisOf,
  bulges,
  chords,
  crossing,
  curve,
  endProblem,
  follow,
  fromFlat,
  halfWidths,
  halfway,
  hasTwin,
  freeName,
  insertPoint,
  lineSize,
  mirrored,
  pastMiddle,
  nameProblem,
  nearest,
  outdated,
  pieces,
  panelProblem,
  planProblem,
  problem,
  removePoint,
  sameShape,
  storedOutlines,
  toggleCorner,
  toFlat,
  tiltFrom,
  topBeside,
  toStored,
  underside,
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
  const file = new URL('../../../fixtures/generators/invented-curves.json', import.meta.url);
  type Case = Outline & { name: string; parts: number; curve: Point[] };
  const { cases } = JSON.parse(readFileSync(file, 'utf8')) as { cases: Case[] };
  expect(cases.length).toBeGreaterThan(5);
  for (const each of cases) same(curve(each, each.parts), each.curve);
  same(chords(shape, 4), curve(outline(shape, [], false), 4));
});

it('is stored as the contract wants it', () => {
  const sheet = { sha256: `sha256:${'a'.repeat(64)}`, turns: 1, scale: 4, at: [10, 20] } as Drawing;
  const on = plan.map(() => basisOf('top', sheet));
  const back = { points: [...plan].reverse(), corners: [5], on };
  const saved = toStored('plan', back, null, [{ slug: 'plan-outline' } as never], 'new-id');
  expect(saved).toMatchObject({ outline_id: 'new-id', slug: 'plan-outline-2', view: 'plan', use: 'silhouette', closed: false });
  expect(saved.points).toEqual(plan); // Turned round, with its corner on the same point.
  expect(saved.corners).toEqual([1]);
  expect(saved.drawing).toMatchObject({ view: 'top', mm_per_pixel: 4, position_mm: [10, 20], quarter_turns: 1 });
  expect(basisFrom(saved.drawing)).toEqual(on[0]);
  // Typed points do not matter, but two places of the drawing leave nothing to name.
  expect(toStored('plan', { ...back, on: [null, ...on.slice(1)] }, saved, [], 'x')).toMatchObject({
    outline_id: 'new-id',
    drawing: saved.drawing,
  });
  const moved = [basisOf('top', { ...sheet, scale: 5 }), ...on.slice(1)];
  expect(toStored('plan', { ...back, on: moved }, saved, [], 'x').drawing).toBeNull();
  expect(storedOutlines([{ ...saved, use: 'reference' }, saved], 'plan')).toEqual([saved]);
  expect(storedOutlines([saved], 'side')).toEqual([]);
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
  expect(toFlat('left', [1300, 320])).toEqual([-1300, 320]);
  expect(toFlat('right', [1300, 320])).toEqual([1300, 320]);
  expect(fromFlat('left', toFlat('left', [12, 34]))).toEqual([12, 34]);
  const sheet = { width: 400, height: 200, turns: 0, scale: 2, at: [100, 50] } as Drawing;
  const from = basisOf('left', sheet);
  const pixel = toFlat('left', [100 + 2 * 30, 50 + 2 * 10]); // 30 right and 10 up of the middle.
  const to = basisOf('left', { ...sheet, turns: 1, scale: 3, at: [0, 0] });
  const [x, z] = fromFlat('left', follow(pixel, from, to));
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

const plan: Point[] = [[2100, 0], [2060, 420], [1500, 820], [0, 900], [-1700, 780], [-2080, 300], [-2100, 0]];

it('draws the same plan line as the generator', () => {
  // Written by half_widths(points, [1]) in src/ves/outline.py. Without the corner the nose is cut.
  const line = halfWidths(outline(plan, [1], false), 8);
  expect(line.length).toBe(44);
  same(line.slice(7, 13), [
    [2065, 367.5], [2060, 420], [1994.371554, 482.486495], [1927.494092, 541.40542], [1859.367615, 596.756775],
    [1789.992123, 648.54056],
  ]);
  same(line.slice(-4), [[-2080, 300], [-2088.502458, 264.815046], [-2095.289927, 228.96865], [-2100, 0]]);
  const smooth = halfWidths(outline(plan, [], false), 8);
  expect(smooth.length).toBe(39);
  same(smooth.slice(0, 3), [[2100, 0], [2091.614623, 327.454738], [2077.60853, 374.765264]]);
  // Traced from tail to nose it is the same line.
  const turned = halfWidths(outline([...plan].reverse(), [], false), 8).reverse();
  expect(worst(smooth, turned)).toBeLessThan(1e-6);
  // So is a line with a square bumper, where the smooth piece goes back and forth in X (D80-1).
  const bumper: Point[] = [
    [2305, 0], [2300, 791], [2297, 940], [1078, 989], [341, 960], [-961, 975], [-975, 1029], [-2224, 950],
    [-2281, 791], [-2306, 0],
  ];
  for (const corners of [[], [2, 5]]) {
    const back = outline([...bumper].reverse(), corners.map((c) => 9 - c).reverse(), false);
    same(halfWidths(back, 8).reverse(), halfWidths(outline(bumper, corners, false), 8));
  }
});

it('names what is wrong with a plan outline', () => {
  const check = (points: Point[], corners: number[] = [], done = true) =>
    planProblem(outline(points, corners, false), done)?.text ?? null;
  expect(check(plan)).toBeNull();
  expect(check([...plan].reverse())).toBeNull();
  expect(check(plan, [], false)).toBe('The line is not finished yet.');
  expect(check([[2000, 0], [1000, -400], [0, 0]])).toBe('Point 2 is on the right half. Trace the left half only.');
  expect(check([[2000, 0], [1000, 400], [1000, 500], [0, 0]])).toMatch(/^The line turns back at point 3\./);
  expect(check([[2000, 0], [1000, 400], [1000, 400]])).toBe('Points 2 and 3 are in the same place.');
  const dip: Point[] = [[1000, 600], [700, 5], [300, 5], [0, 600]];
  expect(check(dip)).toMatch(/^The smooth line crosses the middle of the vehicle after point 2\./);
  expect(check(dip, [1, 2])).toBeNull();
  const swing: Point[] = [[79, 594], [-583, 194], [-1340, 800], [-1954, 120], [-2016, 144], [-2016.3, 735]];
  expect(check(swing, [2, 5])).toMatch(/^The smooth line swings far past its points after point 5\./);
  // The widest place is the only one where the line can go past the outermost point.
  expect(bulges(outline(plan, [], false), 'plan').map((b) => [b.side, b.after])).toEqual([['widest place', 3]]);
});

it('keeps an outline from the front or the rear as the left half, from bottom to top', () => {
  const half: Point[] = [[0, 200], [700, 220], [900, 700], [600, 1380], [0, 1400]];
  const on = half.map(() => null);
  for (const kind of ['front', 'rear'] as const) {
    const down = toStored(kind, { points: [...half].reverse(), corners: [3], on }, null, [], 'id');
    expect(down).toMatchObject({ slug: `${kind}-outline`, view: kind, use: 'silhouette', closed: false, points: half, corners: [1] });
    expect(toStored(kind, { points: half, corners: [1], on }, null, [], 'id')).toEqual(down);
    expect([storedOutlines([down], kind).length, storedOutlines([down], 'side').length]).toEqual([1, 0]);
    expect(lineSize(kind, half)).toEqual([1800, 1400]);
    expect(hasTwin(kind, kind, half)).toBe(true);
  }
  const check = (points: Point[], corners: number[] = [], done = true) => {
    const line = outline(points, corners, false);
    return endProblem(line, curve(line), done)?.text ?? null;
  };
  expect(check(half)).toBeNull();
  expect(check([...half].reverse())).toBeNull();
  expect(check(half, [], false)).toBe('The line is not finished yet.');
  expect(check([...half, [-600, 1380]])).toBe('Point 6 is on the right half. Trace the left half only.');
  expect(check([[0, 200], [900, 700], [0, 200]])).toMatch(/^The line crosses itself|^Both ends/);
  expect(check([[100, 200], [900, 700], [600, 200]], [1])).toMatch(/^Both ends are at the same height/);
  expect([topBeside(outline(half)), topBeside(outline(half.slice(0, 4))), topBeside(outline([...half.slice(0, 4)].reverse()))]).toEqual([0, 600, 600]);
  const sill: Point[] = [[835, 145], [903, 600], [0, 1440]];
  expect([underside(sill), underside([[0, 145], ...sill]), underside([[0, 143], ...sill].reverse() as Point[])]).toEqual([0, 835, 835]);
  expect([85, 100, 115].map((z) => underside([[0, z], ...sill]))).toEqual([835, 835, 835]); // It rises gently, and a build can still lose the body.
  expect(underside([[700, 145], [800, 170], [860, 260], [905, 700], [0, 1440]])).toBe(0); // A rounded edge is no underside.
  const round: Point[] = [[0, 200], [800, 400], [820, 900], [0, 1400]];
  expect(bulges(outline(round, [], false), 'rear').map((b) => b.side)).toContain('widest place');
});

it('reads front and rear into one frame, with the left side on the other side of the view', () => {
  expect(toFlat('rear', [-800, 600])).toEqual([800, 600]);
  expect(toFlat('front', [800, 600])).toEqual([800, 600]);
});

it('reads both plan views into one frame', () => {
  expect(toFlat('top', [-800, 1900])).toEqual([1900, 800]); // The left half is on the left, the nose is up.
  expect(toFlat('under', [800, 1900])).toEqual([1900, 800]);
  expect(fromFlat('top', [1900, 800])).toEqual([-800, 1900]);
});

it('knows which openings stand for their mirror image', () => {
  const box = (low: number, high: number): Point[] => [[low, 500], [high, 500], [high, 700]];
  expect(mirrored('front', box(-600, 600))).toBeNull();
  expect(mirrored('front', box(500, 700))).toBe('apart');
  expect(mirrored('rear', box(-700, -500))).toBe('apart');
  expect(mirrored('front', box(0, 600))).toBe('half');
  expect(mirrored('front', box(-10, 600))).toBe('half');
  expect(mirrored('front', box(-600, 10))).toBe('half');
  expect(mirrored('front', box(-12, 600))).toBeNull();
  expect(mirrored('front', box(-9, 9))).toBeNull(); // A small opening in the middle.
  expect(mirrored('front', box(-9, 30))).toBeNull();
  expect(mirrored('front', box(0, 9))).toBe('half');
  expect(mirrored('side', box(500, 700))).toBeNull();
  expect(mirrored('plan', [[1500, 4], [1500, 600], [700, 600], [700, 0]])).toBe('half');
});

it('finds the point of a half opening that lies too far past the middle', () => {
  const half = (y: number): Point[] => [[0, 960], [560, 960], [500, 1330], [y, 1330]];
  for (const y of [0, 6, -6, -10]) expect(pastMiddle('front', half(y))).toBeNull(); // A build moves these ends.
  expect(pastMiddle('front', half(-12))).toEqual({ index: 3, by: 12 });
  expect(pastMiddle('rear', half(-12).map(([y, z]) => [-y, z]))).toEqual({ index: 3, by: 12 });
  expect(pastMiddle('plan', half(-12).map(([y, x]) => [x, y]))).toEqual({ index: 3, by: 12 });
  expect(pastMiddle('front', half(-600))).toBeNull(); // The whole opening.
  expect(pastMiddle('front', half(-400))).toBeNull(); // Drawn whole, with two different sides.
  expect(pastMiddle('side', half(-12))).toBeNull();
});

it('stores an opening in its own plane, with the name it was given', () => {
  const line = { points: [[-600, 900], [600, 900], [450, 1300]] as Point[], corners: [0], on: [null, null, null] };
  const saved = toStored('opening', line, null, [], 'new-id', { plane: 'front', name: 'windshield' });
  expect(saved).toMatchObject({ outline_id: 'new-id', slug: 'windshield', view: 'front', use: 'opening', closed: true, x: null, drawing: null });
  expect([storedOutlines([saved], 'opening'), storedOutlines([saved], 'side')]).toEqual([[saved], []]);
  expect(freeName('opening', ['opening', 'opening-2'])).toBe('opening-3');
  expect(nameProblem('rear-window.2', ['other'])).toBeNull();
  for (const bad of ['', 'a b', 'Ä', '-a', 'a--b', 'other', 'x'.repeat(97)]) expect(nameProblem(bad, ['other'])).not.toBeNull();
  for (const view of ['front', 'rear', 'left', 'right', 'top', 'under'] as const) {
    const back = fromFlat(view, toFlat(view, [12, 34]));
    expect(back.map((v) => v + 0)).toEqual([12, 34]);
  }
});

it('keeps what a picture says about itself, and only for that picture', () => {
  const sheet = { sha256: `sha256:${'a'.repeat(64)}`, turns: 0, scale: 4, at: [0, 0], width: 1200, height: 800 } as Drawing;
  const points: Point[] = [[0, 400], [900, 400], [900, 900]];
  const place = basisOf('left', sheet);
  const line = { points, corners: [], closed: true, on: points.map(() => place), panel: 'front_door' as const };
  const own = { plane: 'side' as const, name: 'door' };
  const save = (more: object, old: Parameters<typeof toStored>[2] = null) => toStored('panel', { ...line, ...more }, old, [], 'id', own);
  const plain = save({});
  expect(plain).toMatchObject({ use: 'panel', panel: 'front_door', closed: true, view: 'side', drawing: { size_px: [1200, 800] } });
  expect(plain.drawing).not.toHaveProperty('tilt_degrees');
  expect(save({ panel: null, closed: false })).not.toHaveProperty('panel');
  expect(save({ closed: false }).closed).toBe(false);
  const tilt = { sha256: sheet.sha256, view: 'left' as const, degrees: 0, error: null };
  const level = save({ tilt });
  expect(level.drawing).toMatchObject({ tilt_degrees: 0 }); // Zero is an answer.
  expect(level.drawing).not.toHaveProperty('tilt_error_degrees');
  expect(tiltFrom(level.drawing)).toEqual(tilt);
  expect(save({ tilt: { ...tilt, sha256: 'sha256:other' } }).drawing).toEqual(plain.drawing);
  for (const other of [level, save({ panel: 'hood' }), save({ closed: false })]) expect(sameShape(plain, other)).toBe(false);
  // An outline from before schema 1.6 stays as it was until a point is placed anew.
  const { size_px: _, ...older } = plain.drawing!;
  const was = { ...plain, drawing: older, accuracy_mm: 2 };
  const on = points.map(() => basisFrom(older));
  expect(save({ on }, was)).toEqual(was);
  expect(save({ on: on.with(1, place), points: points.with(1, [910, 400]) }, was)).toMatchObject({ accuracy_mm: null, drawing: { size_px: [1200, 800] } });
});

it('names what is wrong with a panel line', () => {
  const check = (points: Point[], plane: 'side' | 'front' | 'plan', closed = false, done = true) => {
    const each = outline(points, [], closed);
    return panelProblem(each, curve(each), plane, done)?.text ?? null;
  };
  const line: Point[] = [[0, 400], [500, 420], [700, 600]];
  expect([check(line, 'side'), check(line, 'front'), check(line, 'front', true)]).toEqual([null, null, null]);
  expect(check(line, 'front', false, false)).toBe('The line is not finished yet.');
  expect(check([[-900, 400], [-500, 420]], 'side')).toBeNull();
  expect(check([[-5, 400], [500, 420]], 'front')).toContain('Point 1 is on the right half');
  expect(check([[900, 100], [500, -5]], 'plan')).toContain('Point 2 is on the right half');
  expect(check([[400, 100], [0, 300], [0, 600], [400, 800]], 'front')).toContain('crosses the middle');
  expect(check([[0, 0], [100, 100], [100, 0], [0, 100]], 'side')).toContain('crosses itself');
});
