// A drawing shown as a flat picture in one fixed view. kept.ts gives it to the project.
import { MathUtils } from 'three';
import type { Vec3 } from './model';

export type FixedView = 'front' | 'rear' | 'left' | 'right' | 'top' | 'under';
export type Point = [number, number];

/** Unit vectors that point right and up on the screen in each fixed view. */
export const PLANES: Record<FixedView, { right: Vec3; up: Vec3 }> = {
  front: { right: [0, 1, 0], up: [0, 0, 1] },
  rear: { right: [0, -1, 0], up: [0, 0, 1] },
  left: { right: [-1, 0, 0], up: [0, 0, 1] },
  right: { right: [1, 0, 0], up: [0, 0, 1] },
  top: { right: [0, -1, 0], up: [1, 0, 0] },
  under: { right: [0, 1, 0], up: [1, 0, 0] },
};
const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

/** World point to millimetres right and up in the view. */
export const flatten = (view: FixedView, p: Vec3): Point => [
  dot(p, PLANES[view].right),
  dot(p, PLANES[view].up),
];
/** Millimetres right and up in the view to the world point on the plane through the origin. */
export const raise = (view: FixedView, [r, u]: Point): Vec3 =>
  PLANES[view].right.map((x, i) => x * r + PLANES[view].up[i] * u) as Vec3;
/** Which world axis runs along the screen, and whether it increases to the right or up. */
export function axisOf(direction: Vec3): { name: 'X' | 'Y' | 'Z'; sign: number } {
  const i = direction.findIndex((v) => v !== 0);
  return { name: (['X', 'Y', 'Z'] as const)[i], sign: direction[i] };
}

export type Drawing = {
  name: string;
  image: HTMLCanvasElement;
  /** Digest of the file. Outlines name the picture by it. */
  sha256: string;
  /** The file itself, if a person loaded it here. Without it, the project has it already. */
  file?: Blob;
  /** Size in pixels of the original file. Marks use these pixels, from the top left. */
  width: number;
  height: number;
  /** Quarter turns to the left. */
  turns: number;
  /** Millimetres per pixel. */
  scale: number;
  /** Where the middle of the picture sits, in millimetres right and up in the view. */
  at: Point;
  opacity: number;
  over: boolean;
  visible: boolean;
  /** Points A and B, in pixels. */
  marks: Point[];
  scaled: boolean;
  placed: boolean;
};
type Sheet = Pick<Drawing, 'width' | 'height' | 'turns' | 'scale' | 'at'>;

const COS = [1, 0, -1, 0];
const SIN = [0, 1, 0, -1];

export function toPlane(d: Sheet, [x, y]: Point): Point {
  const [a, b] = [(x - d.width / 2) * d.scale, (d.height / 2 - y) * d.scale];
  const [c, s] = [COS[d.turns], SIN[d.turns]];
  return [d.at[0] + a * c - b * s, d.at[1] + a * s + b * c];
}
export function toPixel(d: Sheet, [r, u]: Point): Point {
  const [p, q] = [r - d.at[0], u - d.at[1]];
  const [c, s] = [COS[d.turns], SIN[d.turns]];
  const [a, b] = [p * c + q * s, q * c - p * s];
  return [
    MathUtils.clamp(a / d.scale + d.width / 2, 0, d.width),
    MathUtils.clamp(d.height / 2 - b / d.scale, 0, d.height),
  ];
}

/** A part of a fixed view, in millimetres right and up. */
export type Frame = { low: Point; high: Point };

/** What a picture of a place shows: its box with some room around it, in the shape of the picture. */
export function frameOf(view: FixedView, box: number[], shape: number): { box: Frame; frame: Frame } {
  const ends = [box.slice(0, 3), box.slice(3)].map((p) => flatten(view, p as Vec3));
  return around(ends[0], ends[1], shape, 200);
}
/** The same for a part of the drawing, given as left, top, right and bottom in its file. Its scale does not matter. */
export function framePixels(d: Drawing, [left, top, right, bottom]: number[], shape: number): { sheet: Drawing; box: Frame; frame: Frame } {
  const sheet: Drawing = { ...d, scale: 1, at: [0, 0] };
  return { sheet, ...around(toPlane(sheet, [left, top]), toPlane(sheet, [right, bottom]), shape, 40) };
}
function around(a: Point, b: Point, shape: number, least: number): { box: Frame; frame: Frame } {
  const low = [0, 1].map((i) => Math.min(a[i], b[i])) as Point;
  const high = [0, 1].map((i) => Math.max(a[i], b[i])) as Point;
  const [wide, tall] = [high[0] - low[0], high[1] - low[1]];
  const room = Math.max(wide, tall, least) * 0.25;
  const height = Math.max(tall + 2 * room, (wide + 2 * room) / shape);
  const [x, y] = [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2];
  const half = [(height * shape) / 2, height / 2];
  return { box: { low, high }, frame: { low: [x - half[0], y - half[1]], high: [x + half[0], y + half[1]] } };
}

/** Draw the part of a drawing that a frame covers. */
export function cutOut(d: Sheet & Pick<Drawing, 'image'>, { low, high }: Frame, into: HTMLCanvasElement) {
  const ink = into.getContext('2d')!;
  const place = (pixel: Point): Point => {
    const [r, u] = toPlane(d, pixel);
    return [((r - low[0]) / (high[0] - low[0])) * into.width, ((high[1] - u) / (high[1] - low[1])) * into.height];
  };
  const [o, x, y] = [place([0, 0]), place([d.width, 0]), place([0, d.height])];
  const { width, height } = d.image;
  ink.save();
  ink.setTransform((x[0] - o[0]) / width, (x[1] - o[1]) / width, (y[0] - o[0]) / height, (y[1] - o[1]) / height, ...o);
  ink.drawImage(d.image, 0, 0);
  ink.restore();
}

/** Move the picture so that point A sits at the given place. */
export function placeA(d: Drawing, target: Point): Drawing {
  const now = toPlane(d, d.marks[0]);
  return { ...d, placed: true, at: [d.at[0] + target[0] - now[0], d.at[1] + target[1] - now[1]] };
}
/** Change scale or turn while point A, or the middle before there is one, stays where it is. */
function pinned(d: Drawing, change: Partial<Drawing>): Drawing {
  const next = { ...d, ...change };
  return d.marks[0] ? { ...placeA(next, toPlane(d, d.marks[0])), placed: d.placed } : next;
}
export const turn = (d: Drawing) => pinned(d, { turns: (d.turns + 1) % 4 });

export const pixelsApart = (d: Drawing) =>
  d.marks.length === 2 ? Math.hypot(d.marks[1][0] - d.marks[0][0], d.marks[1][1] - d.marks[0][1]) : 0;
export const setScale = (d: Drawing, millimetres: number) =>
  pinned(d, { scale: millimetres / pixelsApart(d), scaled: true });

/** A moved mark makes the scale out of date. A moved point A also loses its position. */
export function setMark(d: Drawing, index: number, pixel: Point): Drawing {
  const marks = [...d.marks];
  marks[index] = pixel;
  return { ...d, marks, scaled: false, placed: index === 0 ? false : d.placed };
}

const LARGEST = 8192; // Bigger textures fail on some graphics cards.

/** Read a picture inside this window. Nothing is sent anywhere. */
export async function readDrawing(file: Blob, name: string, box: { low: Point; high: Point } | null): Promise<Drawing> {
  const [picture, digest] = await Promise.all([
    createImageBitmap(file),
    file.arrayBuffer().then((bytes) => crypto.subtle.digest('SHA-256', bytes)),
  ]);
  const { width, height } = picture;
  const shrink = Math.min(1, LARGEST / Math.max(width, height));
  const image = document.createElement('canvas');
  image.width = Math.max(1, Math.round(width * shrink));
  image.height = Math.max(1, Math.round(height * shrink));
  image.getContext('2d')!.drawImage(picture, 0, 0, image.width, image.height);
  picture.close();
  // A first guess that covers the model, so there is something to line up.
  const low = box?.low ?? [-2000, 0];
  const high = box?.high ?? [2000, 1500];
  return {
    name,
    image,
    sha256: `sha256:${Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('')}`,
    width,
    height,
    turns: 0,
    scale: Math.max(high[0] - low[0], 100) / width,
    at: [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2],
    opacity: 0.6,
    over: false,
    visible: true,
    marks: [],
    scaled: false,
    placed: false,
  };
}
