import type { Page } from '@playwright/test';

/** Left, right, top and bottom of what differs between two canvas pictures. */
export async function difference(page: Page, a: Buffer, b: Buffer) {
  return page.evaluate(
    async (files) => {
      const [one, two] = await Promise.all(
        files.map(async (data) => {
          const image = new Image();
          image.src = `data:image/png;base64,${data}`;
          await image.decode();
          const canvas = document.createElement('canvas');
          canvas.width = image.width;
          canvas.height = image.height;
          const ink = canvas.getContext('2d')!;
          ink.drawImage(image, 0, 0);
          return ink.getImageData(0, 0, image.width, image.height);
        }),
      );
      const [xs, ys]: number[][] = [[], []];
      for (let i = 0; i < one.data.length; i += 4) {
        const gap = [0, 1, 2].reduce((sum, k) => sum + Math.abs(one.data[i + k] - two.data[i + k]), 0);
        if (gap < 60) continue;
        xs.push((i / 4) % one.width);
        ys.push(Math.floor(i / 4 / one.width));
      }
      const ends = (v: number[]) => [v.reduce((m, n) => Math.min(m, n)), v.reduce((m, n) => Math.max(m, n)) + 1];
      return { x: ends(xs), y: ends(ys) };
    },
    [a.toString('base64'), b.toString('base64')],
  );
}
