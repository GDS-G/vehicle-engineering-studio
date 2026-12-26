import type { Page } from '@playwright/test';

/** An invented side view: an ellipse with a flat bottom, drawn from a formula. No real vehicle. */
export const SHEET = {
  width: 1200,
  height: 500,
  /** Millimetres per pixel, and the pixel of the point X 0, Z 0. */
  scale: 4,
  origin: [600, 430] as [number, number],
  a: 2100,
  b: 1150,
  floor: 250,
};

/** X and Z in millimetres at t from 0 to 1: the arch from nose to tail. The floor closes it. */
export const arch = (t: number): [number, number] => [
  SHEET.a * Math.cos(Math.PI * t),
  SHEET.floor + SHEET.b * Math.sin(Math.PI * t),
];

/** Pixels in the picture, from the top left. The nose is on the left unless mirrored. */
export const pixelOf = ([x, z]: [number, number], nose: 'left' | 'right'): [number, number] => [
  SHEET.origin[0] + ((nose === 'left' ? -x : x) / SHEET.scale),
  SHEET.origin[1] - z / SHEET.scale,
];

/** An invented plan view, seen from above with the nose up: an ellipse. The same scale as the side view. */
export const PLAN = { width: 600, height: 1200, origin: [300, 600] as [number, number], half: 900 };
/** X and half width in millimetres at t from 0 to 1, from nose to tail. */
export const flank = (t: number): [number, number] => [SHEET.a * Math.cos(Math.PI * t), PLAN.half * Math.sin(Math.PI * t)];
export const planPixel = ([x, y]: [number, number]): [number, number] => [
  PLAN.origin[0] - y / SHEET.scale,
  PLAN.origin[1] - x / SHEET.scale,
];

/** An invented view from the front or the rear, narrower on the right half, so that swapped sides are noticed. */
export const END = { width: 600, height: 500, origin: [300, 430] as [number, number], half: 900, right: 700, low: 250, high: 1400 };
/** Half width and Z of the left half in millimetres at t from 0 to 1, from the edge of the flat underside to the roof. */
export const rise = (t: number): [number, number] => {
  const angle = Math.PI * (0.25 + 0.75 * t);
  return [END.half * Math.sin(angle), (END.high + END.low) / 2 - ((END.high - END.low) / 2) * Math.cos(angle)];
};
/** The left side of the vehicle is on the left as seen from the rear, and on the right from the front. */
export const endPixel = ([y, z]: [number, number], view: 'Front' | 'Rear'): [number, number] => [
  END.origin[0] + ((view === 'Rear' ? -y : y) / SHEET.scale),
  END.origin[1] - z / SHEET.scale,
];

/** The picture as a PNG, with two magenta squares whose middles are 1000 pixels apart. */
export function sheet(page: Page, nose: 'left' | 'right', turned = false) {
  const path = Array.from({ length: 401 }, (_, i) => pixelOf(arch(i / 400), nose));
  return paint(page, path, SHEET.width, SHEET.height, [[90, 460], [1090, 460]], turned);
}
/** The plan as a PNG, with squares whose middles are 500 pixels apart. */
export function planSheet(page: Page) {
  const left = Array.from({ length: 401 }, (_, i) => flank(i / 400));
  const path = [...left, ...left.map(([x, y]): [number, number] => [x, -y]).reverse()].map(planPixel);
  return paint(page, path, PLAN.width, PLAN.height, [[40, 1170], [540, 1170]]);
}

/** The front or the rear as a PNG, with squares whose middles are 500 pixels apart. */
export function endSheet(page: Page, view: 'Front' | 'Rear') {
  const left = Array.from({ length: 401 }, (_, i) => rise(i / 400));
  const right = left.map(([y, z]): [number, number] => [(-y * END.right) / END.half, z]).reverse();
  return paint(page, [...left, ...right].map((p) => endPixel(p, view)), END.width, END.height, [[40, 460], [540, 460]]);
}

async function paint(
  page: Page,
  path: [number, number][],
  width: number,
  height: number,
  squares: [number, number][],
  turned = false,
) {
  const url = await page.evaluate(
    ({ path, width, height, squares, turned }) => {
      const canvas = document.createElement('canvas');
      [canvas.width, canvas.height] = turned ? [height, width] : [width, height];
      const ink = canvas.getContext('2d')!;
      ink.fillStyle = '#fff';
      ink.fillRect(0, 0, canvas.width, canvas.height);
      // Turned right on paper, so that one turn to the left in the studio makes it upright.
      if (turned) ink.transform(0, 1, -1, 0, height, 0);
      ink.strokeStyle = '#222';
      ink.lineWidth = 2;
      ink.beginPath();
      for (const [x, y] of path) ink.lineTo(x, y);
      ink.closePath();
      ink.stroke();
      ink.fillStyle = '#d000d0';
      for (const [x, y] of squares) ink.fillRect(x, y, 20, 20);
      return canvas.toDataURL('image/png');
    },
    { path, width, height, squares, turned },
  );
  return Buffer.from(url.split(',')[1], 'base64');
}

/** Pixels of a given colour in a canvas picture, in CSS pixels. */
export async function pixels(page: Page, shot: Buffer, colour: 'magenta' | 'violet' | 'amber') {
  return page.evaluate(
    async ({ data, colour }) => {
      const image = new Image();
      image.src = `data:image/png;base64,${data}`;
      await image.decode();
      const canvas = document.createElement('canvas');
      canvas.width = image.width;
      canvas.height = image.height;
      const ink = canvas.getContext('2d')!;
      ink.drawImage(image, 0, 0);
      const { data: rgba } = ink.getImageData(0, 0, image.width, image.height);
      const hits: [number, number][] = [];
      for (let i = 0; i < rgba.length; i += 4) {
        const [r, g, b] = [rgba[i], rgba[i + 1], rgba[i + 2]];
        const hit =
          colour === 'magenta'
            ? r > 180 && g < 60 && b > 180
            : colour === 'amber'
              ? Math.abs(r - 0xb3) < 14 && Math.abs(g - 0x6b) < 14 && Math.abs(b) < 14
              : Math.abs(r - 0x6b) < 14 && Math.abs(g - 0x2f) < 14 && Math.abs(b - 0xb3) < 14;
        if (hit) hits.push([(i / 4) % image.width, Math.floor(i / 4 / image.width)]);
      }
      return hits;
    },
    { data: shot.toString('base64'), colour },
  );
}
