import { expect, test } from 'vitest';
import type { PlacedDrawing } from './contracts.gen';
import type { Drawing } from './drawing';
import { laid, placeOf, samePlace } from './kept';

const drawing = {
  sha256: 'sha256:a', width: 400, height: 200, turns: 1, scale: 12.5, at: [10, 20], scaled: true, placed: true,
} as Drawing;
const place: PlacedDrawing = {
  view: 'left', version: 3, sha256: 'sha256:a', mm_per_pixel: 12.5, position_mm: [10, 20], quarter_turns: 1, size_px: [400, 200],
};

test('a place survives the way to the project and back', () => {
  expect(samePlace(placeOf(drawing), place)).toBe(true);
  const guess = { ...drawing, turns: 0, scale: 7, at: [0, 0] as [number, number], scaled: false, placed: false };
  expect(laid(guess, place)).toMatchObject({ turns: 1, scale: 12.5, at: [10, 20], scaled: true, placed: true });
});

test('a first guess is not stored as a measured scale or position', () => {
  const guess = { ...drawing, scaled: false, placed: false };
  expect(placeOf(guess)).toMatchObject({ mm_per_pixel: null, position_mm: null });
  const back = laid(guess, { ...place, mm_per_pixel: null, position_mm: null });
  expect(back).toMatchObject({ scale: 12.5, at: [10, 20], scaled: false, placed: false });
});

test('a tilt stays with its picture, and only with it', () => {
  const tilted = { ...place, tilt_degrees: 1.5, tilt_error_degrees: 0.2 };
  expect(placeOf(drawing, tilted)).toMatchObject({ tilt_degrees: 1.5, tilt_error_degrees: 0.2 });
  expect(placeOf({ ...drawing, sha256: 'sha256:b' }, tilted)).toMatchObject({ tilt_degrees: null, tilt_error_degrees: null });
});
