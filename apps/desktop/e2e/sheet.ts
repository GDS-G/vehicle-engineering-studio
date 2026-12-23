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

/** The picture as a PNG, with two magenta squares whose middles are 1000 pixels apart. */
export async function sheet(page: Page, nose: 'left' | 'right', turned = false) {
  const path = Array.from({ length: 401 }, (_, i) => pixelOf(arch(i / 400), nose));
  const url = await page.evaluate(
    ({ path, width, height, turned }) => {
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
      ink.fillRect(90, 460, 20, 20);
      ink.fillRect(1090, 460, 20, 20);
      return canvas.toDataURL('image/png');
    },
    { path, width: SHEET.width, height: SHEET.height, turned },
  );
  return Buffer.from(url.split(',')[1], 'base64');
}

/** Pixels of a given colour in a canvas picture, in CSS pixels. */
export async function pixels(page: Page, shot: Buffer, colour: 'magenta' | 'violet') {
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
            : Math.abs(r - 0x6b) < 14 && Math.abs(g - 0x2f) < 14 && Math.abs(b - 0xb3) < 14;
        if (hit) hits.push([(i / 4) % image.width, Math.floor(i / 4 / image.width)]);
      }
      return hits;
    },
    { data: shot.toString('base64'), colour },
  );
}
