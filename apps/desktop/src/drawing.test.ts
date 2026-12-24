import { expect, it } from 'vitest';
import {
  axisOf,
  flatten,
  frameOf,
  framePixels,
  placeA,
  PLANES,
  raise,
  setMark,
  setScale,
  toPixel,
  toPlane,
  turn,
  type Drawing,
  type FixedView,
  type Point,
} from './drawing';

const blank = {
  width: 400,
  height: 200,
  turns: 0,
  scale: 3,
  at: [10, 20],
  marks: [
    [100, 150],
    [300, 150],
  ],
  scaled: false,
  placed: false,
} as unknown as Drawing;
const close = (a: Point, b: Point) => a.forEach((v, i) => expect(v).toBeCloseTo(b[i], 6));

it('turns pixels into view millimetres and back at every turn', () => {
  close(toPlane(blank, [200, 100]), [10, 20]); // The middle.
  close(toPlane(blank, [201, 100]), [13, 20]); // Right.
  close(toPlane(blank, [200, 99]), [10, 23]); // Up.
  close(toPlane({ ...blank, turns: 1 }, [201, 100]), [10, 23]); // Turned left, right is up.
  for (let turns = 0; turns < 4; turns++) {
    const d = { ...blank, turns };
    close(toPixel(d, toPlane(d, [37, 181])), [37, 181]);
  }
});

it('sets scale and position from two points and a distance', () => {
  const before = toPlane(blank, blank.marks[0]);
  const scaled = setScale(blank, 2600);
  expect(scaled.scale).toBe(13);
  close(toPlane(scaled, scaled.marks[0]), before); // A stays where it is.
  let d = placeA(scaled, [-1300, 320]);
  close(toPlane(d, d.marks[1]), [1300, 320]);
  expect([d.scaled, d.placed]).toEqual([true, true]);

  d = turn(d);
  close(toPlane(d, d.marks[0]), [-1300, 320]);
  close(toPlane(d, d.marks[1]), [-1300, 2920]);
  expect(d.placed).toBe(true);

  expect(setMark(d, 1, [310, 150])).toMatchObject({ scaled: false, placed: true });
  expect(setMark(d, 0, [90, 150])).toMatchObject({ scaled: false, placed: false });
});

it('matches the direction each view looks along', () => {
  // Vehicle forward is +X and its left is +Y.
  close(flatten('front', [9, 5, 7]), [5, 7]);
  close(flatten('rear', [9, 5, 7]), [-5, 7]);
  close(flatten('left', [9, 5, 7]), [-9, 7]); // The nose points left.
  close(flatten('right', [9, 5, 7]), [9, 7]);
  close(flatten('top', [9, 5, 7]), [-5, 9]); // The nose points up.
  close(flatten('under', [9, 5, 7]), [5, 9]); // The nose points up, and left is on the right.
  for (const view of Object.keys(PLANES) as FixedView[]) close(flatten(view, raise(view, [4, 6])), [4, 6]);
  expect(axisOf(PLANES.left.right)).toEqual({ name: 'X', sign: -1 });
});

it('a picture of a place keeps its shape, and has room around the place', () => {
  // Plan views look down: the left side of the vehicle is on the left, and forward is up.
  const { box, frame } = frameOf('top', [1000, 200, 0, 1400, 500, 900], 1.5);
  expect(box).toEqual({ low: [-500, 1000], high: [-200, 1400] });
  const [wide, tall] = [frame.high[0] - frame.low[0], frame.high[1] - frame.low[1]];
  expect(wide / tall).toBeCloseTo(1.5);
  expect(tall).toBeCloseTo(600);
  expect([(frame.low[0] + frame.high[0]) / 2, (frame.low[1] + frame.high[1]) / 2]).toEqual([-350, 1200]);
  // A place without a size still shows something.
  expect(frameOf('left', [0, 0, 0, 0, 0, 0], 1.5).frame.high[1]).toBe(50);
});

it('frames a part of a picture by its pixels, turned as it is loaded', () => {
  for (const turns of [0, 1]) {
    const { sheet, box, frame } = framePixels({ ...blank, turns }, [100, 40, 200, 60], 1.5);
    const size = [box.high[0] - box.low[0], box.high[1] - box.low[1]];
    expect(size.map(Math.round)).toEqual(turns ? [20, 100] : [100, 20]);
    close(toPixel(sheet, [(frame.low[0] + frame.high[0]) / 2, (frame.low[1] + frame.high[1]) / 2]), [150, 50]);
    expect((frame.high[0] - frame.low[0]) / (frame.high[1] - frame.low[1])).toBeCloseTo(1.5);
  }
});
