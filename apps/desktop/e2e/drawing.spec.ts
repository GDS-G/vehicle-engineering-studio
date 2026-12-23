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
  await expect(panel).toContainText('Choose Front, Rear, Left, Right, Top or Under.');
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
  await expect(panel).toContainText('Choose Front, Rear, Left, Right, Top or Under.');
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
  for (const view of ['Front', 'Rear', 'Left', 'Right', 'Top', 'Under']) {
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

/** Left, right, top and bottom of what differs between two canvas pictures. */
async function difference(page: Page, a: Buffer, b: Buffer) {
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

test('a scaled drawing lines up with a part of known size in every fixed view', async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto('/');
  await page.getByLabel('New project').fill('Known size');
  await page.keyboard.press('Enter');
  await page.getByRole('button', { name: 'Load synthetic sample' }).click();
  await expect(page.getByTestId('notice')).toContainText('Loaded the synthetic sample', { timeout: 30_000 });

  // Work out the part's corners from the saved project, not from the window.
  const { assembly } = await (
    await page.request.get(`/v1/projects/${page.url().split('/').pop()}/snapshot`)
  ).json();
  const slug = 'battery-tray';
  const start = assembly.instances.find((i: { slug: string }) => i.slug === slug);
  const { bounds } = assembly.parts.find((p: { part_id: string }) => p.part_id === start.part_id);
  let at = [0, 0, 0];
  for (let i = start; i; i = assembly.instances.find((p: { instance_id: string }) => p.instance_id === i.parent_id)) {
    expect(i.transform.rotation_xyzw, 'the sums below ignore rotation').toEqual([0, 0, 0, 1]);
    at = at.map((v, k) => v + i.transform.translation_mm[k]);
  }
  const low = at.map((v, k) => v + bounds.minimum_mm[k]);
  const high = at.map((v, k) => v + bounds.maximum_mm[k]);
  const [X, Y, Z] = [0, 1, 2];

  const item = page.getByRole('treeitem', { name: new RegExp(`^${slug}(,|$)`) });
  await item.click();
  await page.getByRole('button', { name: 'Isolate' }).click();
  await page.keyboard.press('Escape'); // The selection outline is wider than the part.
  await page.getByRole('button', { name: 'Drawing' }).click();
  const panel = page.getByRole('complementary', { name: 'Drawing' });
  const buffer = await picture(page);
  const canvas = page.locator('canvas');
  const type = (name: string, value: number) => panel.getByLabel(name).fill(String(value));

  // For each view: the part's left end, right end and bottom, seen from that side.
  for (const [view, across, left, right, up, bottom] of [
    ['Front', 'Y', low[Y], high[Y], 'Z', low[Z]],
    ['Rear', 'Y', high[Y], low[Y], 'Z', low[Z]],
    ['Left', 'X', high[X], low[X], 'Z', low[Z]],
    ['Right', 'X', low[X], high[X], 'Z', low[Z]],
    ['Top', 'Y', high[Y], low[Y], 'X', low[X]],
    ['Under', 'Y', low[Y], high[Y], 'X', low[X]],
  ] as const) {
    await page.getByRole('button', { name: view, exact: true }).click();
    await expect(panel.getByRole('heading', { name: `Drawing, ${view.toLowerCase()} view` })).toBeVisible();
    await panel.locator('input[type=file]').setInputFiles({ name: `${view}.png`, mimeType: 'image/png', buffer });
    // The squares become the part's two bottom corners.
    await type('Point A X in pixels', 100);
    await type('Point A Y in pixels', 150);
    await type('Point B X in pixels', 300);
    await type('Point B Y in pixels', 150);
    await type('Distance from A to B in millimetres', Math.abs(right - left));
    await panel.getByRole('button', { name: 'Set scale' }).click();
    await type(`Point A ${across} in millimetres`, left);
    await type(`Point A ${up} in millimetres`, bottom);
    await panel.getByRole('button', { name: 'Over' }).click();
    await panel.getByRole('slider', { name: 'Opacity' }).fill('1');
    await page.getByRole('button', { name: 'Fit', exact: true }).click();
    const [a, b] = await squares(page);

    // Find the part on the screen by hiding it, with the drawing off and the camera untouched.
    await panel.getByRole('checkbox', { name: 'Show drawing' }).uncheck();
    const eye = item.locator('.eye');
    await page.mouse.move(0, 0);
    const shown = await canvas.screenshot();
    await eye.click();
    await page.mouse.move(0, 0);
    const part = await difference(page, shown, await canvas.screenshot());
    await eye.click();
    await panel.getByRole('checkbox', { name: 'Show drawing' }).check();

    for (const [got, want] of [
      [a[0], part.x[0]],
      [b[0], part.x[1]],
      [a[1], part.y[1]],
      [b[1], part.y[1]],
    ]) {
      expect(Math.abs(got - want), `${view}: ${got} and ${want}`).toBeLessThan(2);
    }

    // A scale that is 5% wrong must show, or the match above means nothing.
    await type('Distance from A to B in millimetres', Math.abs(right - left) * 1.05);
    await panel.getByRole('button', { name: 'Set scale' }).click();
    const [, wrong] = await squares(page);
    expect(wrong[0] - part.x[1], `${view} with a wrong scale`).toBeGreaterThan(4);
  }
});

test('a very large drawing stays visible behind and over the model', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('New project').fill('Large sheet');
  await page.keyboard.press('Enter');
  await page.getByRole('button', { name: 'Load synthetic sample' }).click();
  await expect(page.getByTestId('notice')).toContainText('Loaded the synthetic sample', { timeout: 30_000 });
  await page.getByRole('button', { name: 'Drawing' }).click();
  const panel = page.getByRole('complementary', { name: 'Drawing' });
  const buffer = await picture(page);
  const type = (name: string, value: number) => panel.getByLabel(name).fill(String(value));
  const fit = page.getByRole('button', { name: 'Fit', exact: true });

  for (const [view, across, up] of [
    ['Left', 'X', 'Z'],
    ['Top', 'Y', 'X'],
  ]) {
    await page.getByRole('button', { name: view, exact: true }).click();
    await expect(panel.getByRole('heading', { name: `Drawing, ${view.toLowerCase()} view` })).toBeVisible();
    await panel.locator('input[type=file]').setInputFiles({ name: `${view}.png`, mimeType: 'image/png', buffer });
    await type('Point A X in pixels', 100);
    await type('Point A Y in pixels', 150);
    await type('Point B X in pixels', 300);
    await type('Point B Y in pixels', 150);
    // The picture is 400 pixels wide, so 40 m and then 200 m.
    for (const apart of [20_000, 100_000]) {
      await type('Distance from A to B in millimetres', apart);
      await panel.getByRole('button', { name: 'Set scale' }).click();
      await type(`Point A ${across} in millimetres`, apart / 2);
      await type(`Point A ${up} in millimetres`, -3000);
      await fit.click();
      for (const layer of ['Behind', 'Over']) {
        await panel.getByRole('button', { name: layer }).click();
        await panel.getByRole('slider', { name: 'Opacity' }).fill('1');
        const [a, b] = await squares(page);
        expect(b[0] - a[0], `${view}, ${apart} mm, ${layer}`).toBeGreaterThan(100);
      }
    }
  }

  // The model is still there in perspective, from as far away.
  await page.getByRole('button', { name: 'Orthographic' }).click();
  const canvas = page.locator('canvas');
  await page.mouse.move(0, 0);
  const shown = await canvas.screenshot();
  await page.getByRole('treeitem', { name: /^frame(,|$)/ }).locator('.eye').click();
  await page.mouse.move(0, 0);
  const model = await difference(page, shown, await canvas.screenshot());
  expect(model.x[1] - model.x[0]).toBeGreaterThan(0);
});

test('only the latest drawing chosen for a view is used', async ({ page }) => {
  // Hold back pictures whose name starts with "slow" until the test lets them go.
  await page.addInitScript(() => {
    const decode = window.createImageBitmap.bind(window);
    const waiting: (() => void)[] = [];
    Object.assign(window, {
      release: () => waiting.splice(0).forEach((go) => go()),
      createImageBitmap: async (file: File) => {
        if (file.name?.startsWith('slow')) await new Promise<void>((go) => waiting.push(go));
        return decode(file);
      },
    });
  });
  const release = async () => {
    await page.evaluate(() => (window as unknown as { release: () => void }).release());
    await page.waitForTimeout(300);
  };
  await page.goto('/');
  await page.getByLabel('New project').fill('Two pictures');
  await page.keyboard.press('Enter');
  await page.getByRole('button', { name: 'Drawing' }).click();
  const panel = page.getByRole('complementary', { name: 'Drawing' });
  const buffer = await picture(page);
  const choose = (name: string, data = buffer) =>
    panel.locator('input[type=file]').setInputFiles({ name, mimeType: 'image/png', buffer: data });
  const go = async (view: string) => {
    await page.getByRole('button', { name: view, exact: true }).click();
    await expect(panel.getByRole('heading', { name: `Drawing, ${view.toLowerCase()} view` })).toBeVisible();
  };
  await go('Left');

  // An older, slower picture never replaces the newer one or its marks.
  await choose('slow.png');
  await choose('quick.png');
  await expect(panel).toContainText('quick.png');
  await panel.getByLabel('Point A X in pixels').fill('100');
  await panel.getByLabel('Point A Y in pixels').fill('150');
  await release();
  await expect(panel).toContainText('quick.png');
  await expect(panel.getByLabel('Point A X in pixels')).toHaveValue('100');

  // An older file that turns out to be broken says nothing.
  await choose('slow-broken.png', Buffer.from('not a picture'));
  await choose('second.png');
  await expect(panel).toContainText('second.png');
  await release();
  await expect(panel).not.toContainText('could not be read');

  // A removed drawing does not come back.
  await choose('slow.png');
  await panel.getByRole('button', { name: 'Remove' }).click();
  await release();
  await expect(panel.getByRole('button', { name: 'Remove' })).toHaveCount(0);
  await expect(panel).not.toContainText('slow.png');

  // Each view counts its own requests, and a late picture leaves marking in another view alone.
  await choose('slow-left.png');
  await go('Top');
  await choose('top.png');
  await expect(panel).toContainText('top.png');
  const mark = panel.getByRole('button', { name: /^Mark/ });
  await mark.click();
  const marking = await mark.getAttribute('aria-pressed');
  await release();
  expect(marking).toBe('true');
  await expect(mark).toHaveAttribute('aria-pressed', 'true');
  await go('Left');
  await expect(panel).toContainText('slow-left.png');
});
