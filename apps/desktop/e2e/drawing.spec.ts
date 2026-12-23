import { expect, test, type Page } from '@playwright/test';

/** An invented picture: white, with two dark squares 200 pixels apart. */
async function picture(page: Page) {
  const url = await page.evaluate(() => {
    const canvas = document.createElement('canvas');
    canvas.width = 400;
    canvas.height = 200;
    const ink = canvas.getContext('2d')!;
    ink.fillStyle = '#fff';
    ink.fillRect(0, 0, 400, 200);
    ink.fillStyle = '#d000d0';
    ink.fillRect(90, 140, 20, 20);
    ink.fillRect(290, 140, 20, 20);
    return canvas.toDataURL('image/png');
  });
  return Buffer.from(url.split(',')[1], 'base64');
}

/** Middles of the two squares on the screen, from left to right, in canvas CSS pixels. */
async function squares(page: Page) {
  const shot = (await page.locator('canvas').screenshot()).toString('base64');
  return page.evaluate(async (data) => {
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
      if (rgba[i] > 180 && rgba[i + 1] < 60 && rgba[i + 2] > 180) {
        hits.push([(i / 4) % image.width, Math.floor(i / 4 / image.width)]);
      }
    }
    const xs = hits.map((h) => h[0]);
    const middle = (Math.min(...xs) + Math.max(...xs)) / 2;
    return [hits.filter((h) => h[0] < middle), hits.filter((h) => h[0] >= middle)].map((side) =>
      [0, 1].map((k) => {
        const v = side.map((h) => h[k]);
        return (Math.min(...v) + Math.max(...v) + 1) / 2;
      }),
    );
  }, shot);
}

test('a local drawing is scaled by two points, stays put, and is never sent', async ({ page }) => {
  const sent: string[] = [];
  page.on('request', (r) => sent.push(`${r.method()} ${r.url()} ${r.postDataBuffer()?.toString('latin1') ?? ''}`));
  await page.goto('/');
  await page.getByLabel('New project').fill('Overlay');
  await page.keyboard.press('Enter');
  await page.getByRole('button', { name: 'Load synthetic sample' }).click();
  await expect(page.getByTestId('notice')).toContainText('Loaded the synthetic sample', { timeout: 30_000 });

  await page.getByRole('button', { name: 'Drawing' }).click();
  const panel = page.getByRole('complementary', { name: 'Drawing' });
  await expect(panel).toContainText('Choose Front, Rear, Left, Right or Top.');
  await expect(panel).toContainText('Drawings stay on this computer.');
  await page.getByRole('button', { name: 'Left', exact: true }).click();
  await expect(panel.getByRole('heading', { name: 'Drawing, left view' })).toBeVisible();

  const file = panel.locator('input[type=file]');
  await file.setInputFiles({ name: 'notes.png', mimeType: 'image/png', buffer: Buffer.from('not a picture') });
  await expect(panel.getByRole('alert')).toContainText('notes.png could not be read as a picture.');
  const marker = 'invented-side-view.png';
  const buffer = await picture(page);
  const before = sent.length;
  await file.setInputFiles({ name: marker, mimeType: 'image/png', buffer });
  await expect(panel.getByText(marker)).toBeVisible();
  const accuracy = panel.getByRole('status', { name: 'Drawing accuracy' });
  await expect(accuracy).toHaveText('Not to scale yet.');
  await expect(page.getByRole('slider', { name: 'Explode' })).toBeDisabled();

  // Mark the squares by clicking them. They are at pixels 100, 150 and 300, 150.
  await panel.getByRole('button', { name: 'Over' }).click();
  await panel.getByRole('slider', { name: 'Opacity' }).fill('1');
  await page.getByRole('button', { name: 'Fit', exact: true }).click();
  await panel.getByRole('button', { name: 'Mark points' }).click();
  const canvas = page.locator('canvas');
  const spots = await squares(page);
  await canvas.click({ position: { x: spots[0][0], y: spots[0][1] } });
  await expect(panel).toContainText('Click point B');
  await canvas.click({ position: { x: spots[1][0], y: spots[1][1] } });
  await expect(panel.getByLabel('Point B X in pixels')).not.toHaveValue('');
  const pixel = async (name: string) => Number(await panel.getByLabel(name).inputValue());
  for (const [name, want] of [
    ['Point A X in pixels', 100],
    ['Point A Y in pixels', 150],
    ['Point B X in pixels', 300],
    ['Point B Y in pixels', 150],
  ] as const) {
    expect(Math.abs((await pixel(name)) - want), name).toBeLessThan(2);
    await panel.getByLabel(name).fill(String(want)); // Exact pixels can be typed.
  }
  await panel.getByLabel('Distance from A to B in millimetres').fill('2600');
  await page.keyboard.press('Enter');
  await expect(accuracy).toHaveText('1 px is 13 mm. Not positioned yet.');
  await panel.getByLabel('Point A X in millimetres').fill('1300');
  await panel.getByLabel('Point A Z in millimetres').fill('320');
  await expect(accuracy).toHaveText('1 px is 13 mm.');

  // Dragging pans. The view cannot rotate, so the squares stay level and equally far apart.
  await page.getByRole('button', { name: 'Fit', exact: true }).click();
  const placed = await squares(page);
  const box = (await canvas.boundingBox())!;
  await page.mouse.move(box.x + 200, box.y + 100);
  await page.mouse.down();
  await page.mouse.move(box.x + 230, box.y + 120, { steps: 4 });
  await page.mouse.up();
  await expect(page.getByRole('button', { name: 'Left', exact: true })).toHaveAttribute('aria-pressed', 'true');
  const moved = await squares(page);
  expect(moved[0]).not.toEqual(placed[0]);
  expect(Math.abs(moved[1][0] - moved[0][0] - (placed[1][0] - placed[0][0]))).toBeLessThan(2);
  expect(Math.abs(moved[1][1] - moved[0][1])).toBeLessThan(2);

  // Pick on model puts A on a corner of the model.
  await page.getByRole('button', { name: 'Fit', exact: true }).click();
  await panel.getByRole('button', { name: 'Behind' }).click();
  await panel.getByRole('button', { name: 'Pick on model' }).click();
  await canvas.click({ position: { x: box.width / 2, y: box.height / 2 } });
  await expect(panel.getByRole('button', { name: 'Pick on model' })).toHaveAttribute('aria-pressed', 'false');
  await expect(accuracy).toHaveText('1 px is 13 mm.');

  // Another view has its own drawing. Iso frees the camera, and coming back finds the drawing.
  await page.getByRole('button', { name: 'Front', exact: true }).click();
  await expect(panel.getByRole('button', { name: 'Load drawing' })).toBeVisible();
  await page.getByRole('button', { name: 'Iso', exact: true }).click();
  await expect(panel).toContainText('Choose Front, Rear, Left, Right or Top.');
  await expect(page.getByRole('slider', { name: 'Explode' })).toBeEnabled();
  await page.getByRole('button', { name: 'Left', exact: true }).click();
  await expect(panel.getByText(marker)).toBeVisible();

  // Nothing about the picture left the window, and nothing was written.
  const after = sent.slice(before);
  expect(after.filter((r) => !r.startsWith('GET '))).toEqual([]);
  const secret = buffer.toString('base64').slice(60, 100);
  expect(after.filter((r) => r.includes('invented') || r.includes(secret) || r.includes('IHDR'))).toEqual([]);
  const kept = await page.evaluate(async () => [
    JSON.stringify(localStorage) + JSON.stringify(sessionStorage),
    (await indexedDB.databases()).length,
  ]);
  expect(kept[0]).not.toContain('invented');
  expect(kept[1]).toBe(0);
});

test('every fixed view shows its drawing upright and unmirrored', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('New project').fill('Views');
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('revision')).toHaveText('Revision 0');
  await page.getByRole('button', { name: 'Drawing' }).click(); // No model is needed.
  const panel = page.getByRole('complementary', { name: 'Drawing' });
  const buffer = await picture(page);
  for (const view of ['Front', 'Rear', 'Left', 'Right', 'Top']) {
    await page.getByRole('button', { name: view, exact: true }).click();
    await expect(panel.getByRole('heading', { name: `Drawing, ${view.toLowerCase()} view` })).toBeVisible();
    await panel.locator('input[type=file]').setInputFiles({ name: `${view}.png`, mimeType: 'image/png', buffer });
    await panel.getByRole('button', { name: 'Over' }).click();
    await panel.getByRole('slider', { name: 'Opacity' }).fill('1');
    await page.getByRole('button', { name: 'Fit', exact: true }).click();
    // The left square on the screen is the left one in the file, so nothing is mirrored.
    const [left, right] = await squares(page);
    await panel.getByRole('button', { name: 'Mark points' }).click();
    const canvas = page.locator('canvas');
    await canvas.click({ position: { x: left[0], y: left[1] } });
    await canvas.click({ position: { x: right[0], y: right[1] } });
    await expect(panel.getByLabel('Point B X in pixels')).not.toHaveValue('');
    const x = async (point: string) => Number(await panel.getByLabel(`Point ${point} X in pixels`).inputValue());
    const y = Number(await panel.getByLabel('Point A Y in pixels').inputValue());
    expect(Math.abs((await x('A')) - 100), view).toBeLessThan(2);
    expect(Math.abs((await x('B')) - 300), view).toBeLessThan(2);
    expect(Math.abs(y - 150), view).toBeLessThan(2);
    const height = (await canvas.boundingBox())!.height;
    expect(left[1], view).toBeGreaterThan(height / 2); // The squares are in the lower half.
  }
});
