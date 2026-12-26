import { expect, test, type Page } from './test';
import { curve, halfWidths, type Outline } from '../src/outline';
import { arch, END, endPixel, endSheet, flank, pixelOf, pixels, planPixel, planSheet, rise, sheet, SHEET } from './sheet';

type Pair = [number, number];

async function open(page: Page, name: string) {
  await page.goto('/');
  await page.getByLabel('New project').fill(name);
  await page.keyboard.press('Enter');
  await page.getByRole('button', { name: 'Drawing' }).click();
  return page.getByRole('complementary', { name: 'Drawing' });
}

/** Load the invented sheet, set its scale and place it, all by typing. */
async function calibrate(page: Page, view: 'Left' | 'Right', turned = false) {
  const panel = page.getByRole('complementary', { name: 'Drawing' });
  await page.getByRole('button', { name: view, exact: true }).click();
  await expect(panel.getByRole('heading', { name: `Drawing, ${view.toLowerCase()} view` })).toBeVisible();
  const nose = view === 'Left' ? 'left' : 'right';
  await panel
    .locator('input[type=file]')
    .setInputFiles({ name: 'invented.png', mimeType: 'image/png', buffer: await sheet(page, nose, turned) });
  if (turned) await panel.getByRole('button', { name: 'Turn 90° left' }).click();
  // Two points on the bottom edge, in pixels of the file, away from the squares that the test looks for.
  const [a, b]: Pair[] = turned ? [[30, 300], [30, 900]] : [[300, 470], [900, 470]];
  const type = (name: string, value: number) => panel.getByLabel(name).fill(String(value));
  await type('Point A X in pixels', a[0]);
  await type('Point A Y in pixels', a[1]);
  await type('Point B X in pixels', b[0]);
  await type('Point B Y in pixels', b[1]);
  await type('Distance from A to B in millimetres', 600 * SHEET.scale);
  await panel.getByRole('button', { name: 'Set scale' }).click();
  await type('Point A X in millimetres', (300 - SHEET.origin[0]) * SHEET.scale * (view === 'Left' ? -1 : 1));
  await type('Point A Z in millimetres', (SHEET.origin[1] - 470) * SHEET.scale);
  await expect(panel.getByRole('status', { name: 'Drawing accuracy' })).toHaveText(`1 px is ${SHEET.scale} mm.`);
  await panel.getByRole('button', { name: 'Over' }).click();
  await panel.getByRole('slider', { name: 'Opacity' }).fill('1');
  await page.getByRole('button', { name: 'Fit', exact: true }).click();
  return screen(page, nose);
}

/** From millimetres to the screen, and millimetres per screen pixel. Measured on the squares in the picture and not asked of the studio. */
async function screen(page: Page, nose: 'left' | 'right') {
  const { from, zoom } = await squares(page, 1000);
  return { at: (p: Pair) => from(pixelOf(p, nose), [100, 470]), perPixel: SHEET.scale / zoom };
}
/** Finds the two magenta squares. Their middles are the given number of drawing pixels apart. */
async function squares(page: Page, gap: number) {
  const hits = await pixels(page, await page.locator('canvas').screenshot(), 'magenta');
  const middle = hits.reduce((sum, h) => sum + h[0], 0) / hits.length;
  const [a, b] = [hits.filter((h) => h[0] < middle), hits.filter((h) => h[0] >= middle)].map((side) =>
    [0, 1].map((k) => (Math.min(...side.map((h) => h[k])) + Math.max(...side.map((h) => h[k])) + 1) / 2),
  );
  const zoom = (b[0] - a[0]) / gap;
  /** From a pixel of the drawing to the screen, given the pixel of the left square. */
  const from = ([x, y]: Pair, [x0, y0]: Pair): Pair => [a[0] + (x - x0) * zoom, a[1] + (y - y0) * zoom];
  return { from, zoom };
}

const click = (page: Page, [x, y]: Pair) => page.locator('canvas').click({ position: { x, y } });

/** Every point as the panel shows it. */
async function read(page: Page, across: 'Z' | 'Y' = 'Z', along: 'X' | 'Y' = 'X'): Promise<Outline> {
  const panel = page.getByRole('complementary', { name: 'Drawing' });
  const chosen = panel.getByRole('status', { name: 'Selected point' });
  const next = panel.getByRole('button', { name: 'Next point' });
  await next.click();
  while (!(await chosen.textContent())!.startsWith('Point 1 of')) await next.click();
  const count = Number((await chosen.textContent())!.split(' ').pop());
  const found: Outline = { points: [], corners: [], closed: true };
  for (let i = 0; i < count; i++) {
    await expect(chosen).toHaveText(`Point ${i + 1} of ${count}`);
    const [x, z] = await Promise.all(
      [along, across].map((axis) => panel.getByLabel(`Outline point ${axis} in millimetres`).inputValue()),
    );
    found.points.push([Number(x), Number(z)]);
    if (await panel.getByRole('checkbox', { name: 'Corner' }).isChecked()) found.corners.push(i);
    await next.click();
  }
  return found;
}

const distance = (p: Pair, line: Pair[]) =>
  Math.min(
    ...line.slice(1).map((b, i) => {
      const a = line[i];
      const [dx, dy] = [b[0] - a[0], b[1] - a[1]];
      const t = Math.min(Math.max(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1), 0), 1);
      return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
    }),
  );
const TRUE_LINE: Pair[] = Array.from({ length: 501 }, (_, i) => arch(i / 500));
const furthest = (outline: Outline) => {
  const line = curve(outline);
  return Math.max(...TRUE_LINE.map((p) => distance(p, line)));
};

for (const [view, turned] of [
  ['Left', false],
  ['Right', false],
  ['Left', true],
] as const) {
  test(`a traced outline measures right on a ${turned ? 'turned ' : ''}drawing in the ${view} view`, async ({ page }) => {
    test.setTimeout(120_000);
    // Large enough that one screen pixel covers less than one pixel of the drawing.
    await page.setViewportSize({ width: 2600, height: 1300 });
    const panel = await open(page, 'Trace');
    const { at, perPixel } = await calibrate(page, view, turned);
    expect(perPixel).toBeLessThan(SHEET.scale);
    await panel.getByRole('button', { name: 'Trace outline' }).click();
    const goal = Array.from({ length: 17 }, (_, i) => arch(i / 16));
    for (const p of goal) await click(page, at(p));
    const state = panel.getByRole('status', { name: 'Outline state' });
    await expect(state).toHaveText('The line is not closed yet.');
    await click(page, at(goal[0])); // The first point closes the line.
    await expect(state).toContainText('17 points, 0 corners.');
    for (const i of [0, 16]) {
      await click(page, at(goal[i]));
      await expect(panel.getByRole('status', { name: 'Selected point' })).toHaveText(`Point ${i + 1} of 17`);
      await panel.getByRole('checkbox', { name: 'Corner' }).check();
    }
    await expect(state).toContainText('2 corners.');

    // Allowed: one pixel of the drawing, and what the curve itself differs between the points.
    const got = await read(page);
    expect(got.corners).toEqual([0, 16]);
    const slack = SHEET.scale;
    got.points.forEach((p, i) => {
      expect(Math.hypot(p[0] - goal[i][0], p[1] - goal[i][1]), `point ${i + 1}`).toBeLessThan(slack);
    });
    const ideal = furthest({ points: goal, corners: [0, 16], closed: true });
    expect(furthest(got)).toBeLessThan(ideal + slack);

    // The line on the screen lies on the drawn shape too.
    await page.keyboard.press('Escape');
    await panel.getByRole('button', { name: 'Edit outline' }).click();
    await page.mouse.move(0, 0);
    const violet = await pixels(page, await page.locator('canvas').screenshot(), 'violet');
    expect(violet.length).toBeGreaterThan(500);
    const drawn = [...TRUE_LINE, TRUE_LINE[0]].map(at);
    const off = Math.max(...violet.map(([x, y]) => distance([x + 0.5, y + 0.5], drawn)));
    expect(off).toBeLessThan(8); // Half of a corner mark reaches 6 pixels from the line.

    // A point that is 40 mm wrong is found, or the checks above mean nothing. The others stay.
    await click(page, at(goal[8]));
    await panel.getByLabel('Outline point Z in millimetres').fill(String(goal[8][1] + 40));
    const wrong = await read(page);
    expect(furthest(wrong)).toBeGreaterThan(ideal + slack);
    expect(wrong.points.filter((_, i) => i !== 8)).toEqual(got.points.filter((_, i) => i !== 8));
  });
}

test('one point is corrected by dragging, and undo brings it back', async ({ page }) => {
  test.setTimeout(90_000);
  const panel = await open(page, 'Correct');
  await expect(panel.getByRole('button', { name: 'Trace outline' })).toHaveCount(0); // No view yet.
  const { at, perPixel } = await calibrate(page, 'Left');
  await panel.getByRole('button', { name: 'Trace outline' }).click();
  const goal = Array.from({ length: 9 }, (_, i) => arch(i / 8));
  const wrong = goal.map((p, i): Pair => (i === 4 ? [p[0] + 200, p[1] - 200] : p));
  for (const p of [...wrong, wrong[0]]) await click(page, at(p));
  const before = await read(page);

  const box = (await page.locator('canvas').boundingBox())!;
  const mouse = (p: Pair): Pair => [box.x + at(p)[0], box.y + at(p)[1]];
  await page.mouse.move(...mouse(wrong[4]));
  await page.mouse.down();
  await page.mouse.move(...mouse(goal[4]), { steps: 6 });
  await page.mouse.up();
  const after = await read(page);
  expect(Math.hypot(after.points[4][0] - goal[4][0], after.points[4][1] - goal[4][1])).toBeLessThan(1.5 * perPixel);
  expect(after.points.filter((_, i) => i !== 4)).toEqual(before.points.filter((_, i) => i !== 4));
  // The view did not move with the drag. Dragging beside the points moves the view and no point.
  expect((await screen(page, 'left')).at(goal[0])).toEqual(at(goal[0]));
  const pan = async (by: number) => {
    const [x, y] = mouse([0, 700]);
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + by, y, { steps: 4 });
    await page.mouse.up();
  };
  await pan(30);
  expect((await screen(page, 'left')).at(goal[0])[0] - at(goal[0])[0]).toBeCloseTo(30, 0);
  await pan(-30);
  expect(await read(page)).toEqual(after);

  await page.locator('canvas').focus();
  await page.keyboard.press('Control+z'); // The whole drag is one step.
  expect(await read(page)).toEqual(before);
  await panel.getByRole('button', { name: 'Redo' }).click();
  expect(await read(page)).toEqual(after);

  // A double click on the line adds a point there. Away from the line it does nothing.
  const state = panel.getByRole('status', { name: 'Outline state' });
  const spot = curve(after).find((_, i) => i === 48)!;
  await page.locator('canvas').dblclick({ position: { x: at([0, 700])[0], y: at([0, 700])[1] } });
  await expect(state).toContainText('9 points');
  await page.locator('canvas').dblclick({ position: { x: at(spot)[0], y: at(spot)[1] } });
  await expect(state).toContainText('10 points');
  await expect(panel.getByRole('status', { name: 'Selected point' })).toHaveText('Point 3 of 10');

  // Lines that cross are named and not called finished.
  await panel.getByLabel('Outline point X in millimetres').fill('-3000');
  await expect(state).toContainText('The line crosses itself near X');
  await panel.getByRole('button', { name: 'Undo' }).click();
  await expect(state).toContainText('10 points, 0 corners.');

  // Other views do not show or edit it. The outline waits in both side views.
  await page.getByRole('button', { name: 'Front', exact: true }).click();
  await expect(panel.getByRole('heading', { name: 'Side outline' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Right', exact: true }).click();
  await expect(state).toContainText('10 points');
});

test('an outline can be made with the keyboard alone', async ({ page }) => {
  const panel = await open(page, 'Keyboard');
  await calibrate(page, 'Right');
  await panel.getByRole('button', { name: 'Trace outline' }).press('Enter');
  const add = panel.getByRole('button', { name: 'Add point' });
  const box: Pair[] = [[-1500, 200], [1500, 200], [1500, 900], [-1500, 900]];
  for (const p of box) {
    await add.press('Enter');
    await panel.getByLabel('Outline point X in millimetres').fill(String(p[0]));
    await panel.getByLabel('Outline point Z in millimetres').fill(String(p[1]));
  }
  const canvas = page.locator('canvas');
  const state = panel.getByRole('status', { name: 'Outline state' });
  await canvas.press('Enter');
  await expect(state).toContainText('4 points, 0 corners.');
  for (let i = 0; i < 4; i++) {
    await canvas.press(']');
    await canvas.press('c');
  }
  await expect(state).toHaveText('4 points, 4 corners. 3000 mm long, top 900 mm above the ground.');
  await canvas.press('ArrowRight');
  await canvas.press('Shift+ArrowUp');
  const moved = await read(page);
  expect(moved.points).toEqual([...box.slice(0, 3), [-1499, 910]]);
  expect(moved.corners).toEqual([0, 1, 2, 3]);
  await canvas.press('[');
  await canvas.press('Delete');
  await expect(state).toContainText('3 points, 3 corners.');
  await canvas.press('Escape');
  await expect(panel.getByRole('button', { name: 'Edit outline' })).toHaveAttribute('aria-pressed', 'false');
});

test('an unsaved outline is not lost by accident, and nothing is sent', async ({ page }) => {
  const sent: string[] = [];
  const panel = await open(page, 'Unsaved');
  await panel.getByText('Choose Front').waitFor();
  await page.getByRole('button', { name: 'Left', exact: true }).click();
  await panel
    .locator('input[type=file]')
    .setInputFiles({ name: 'invented.png', mimeType: 'image/png', buffer: await sheet(page, 'left') });
  await expect(panel).toContainText('Set the scale and the position of A first.');
  await expect(panel.getByRole('button', { name: 'Trace outline' })).toBeDisabled();
  const { at } = await calibrate(page, 'Left');
  page.on('request', (r) => r.method() !== 'GET' && sent.push(`${r.method()} ${r.url()}`));
  await panel.getByRole('button', { name: 'Trace outline' }).click();
  const goal = [0, 0.3, 0.6, 1].map(arch);
  for (const p of [...goal, goal[0]]) await click(page, at(p));
  await expect(panel).toContainText('Not saved');
  const before = await read(page);

  // A corrected scale leaves the millimetres alone until the person moves the outline.
  await panel.getByRole('button', { name: 'Edit outline' }).click();
  await panel.getByLabel('Distance from A to B in millimetres').fill('4800');
  await panel.getByRole('button', { name: 'Set scale' }).click();
  await expect(panel).toContainText('after 4 points were placed on it.');
  await panel.getByRole('button', { name: 'Edit outline' }).click();
  expect(await read(page)).toEqual(before);
  await panel.getByRole('button', { name: 'Move them with the drawing' }).click();
  await expect(panel).not.toContainText('after 4 points were placed on it.');
  const twice = await read(page);
  const wide = (o: Outline) => o.points[0][0] - o.points[3][0];
  expect(Math.abs(wide(twice) / wide(before) - 2)).toBeLessThan(0.001);

  // The browser asks before it closes the tab.
  const asked = page.waitForEvent('dialog');
  await page.close({ runBeforeUnload: true });
  const dialog = await asked;
  expect(dialog.type()).toBe('beforeunload');
  await dialog.dismiss();

  await page.getByRole('button', { name: 'All projects' }).click();
  await expect(page.getByText('The outline is not saved and will be lost.')).toBeVisible();
  await page.getByRole('button', { name: 'Stay' }).click();
  expect(await read(page)).toEqual(twice);
  // So does the Back button, every time, and staying keeps the address of the project.
  const address = page.url();
  for (let i = 0; i < 2; i++) {
    await page.goBack();
    await expect(page.getByText('The outline is not saved and will be lost.')).toBeVisible();
    expect(page.url()).toBe(address);
    await page.getByRole('button', { name: 'Stay' }).click();
  }
  expect(await read(page)).toEqual(twice);
  await page.goBack();
  await page.getByRole('button', { name: 'Leave anyway' }).click();
  await expect(page.getByLabel('New project')).toBeVisible();
  expect(sent).toEqual([]);
});

test('a missing outermost point and a wrong size are pointed out', async ({ page }) => {
  test.setTimeout(60_000);
  const panel = await open(page, 'Hints');
  await expect(page.getByTestId('revision')).toHaveText('Revision 0');
  const project = page.url().split('/').pop();
  const tall = SHEET.floor + SHEET.b;
  const reply = await page.request.post(`/v1/projects/${project}/commands`, {
    headers: { origin: new URL(page.url()).origin },
    data: {
      schema_version: '1.0',
      project_id: project,
      base_revision: 0,
      idempotency_key: crypto.randomUUID(),
      operation: 'set_vehicle_spec',
      args: {
        vehicle_id: crypto.randomUUID(),
        name: 'Invented',
        length_mm: 2 * SHEET.a,
        height_mm: tall + 100,
        unknown_reasons: Object.fromEntries(
          ['width_mm', 'wheelbase_mm', 'front_overhang_mm', 'rear_overhang_mm', 'track_mm', 'rim_diameter_in'].map((k) => [k, 'Test']),
        ),
        provenance: 'Invented for a test',
      },
    },
  });
  expect(reply.ok(), await reply.text()).toBe(true);
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');

  // No point on the top of the arch, so the line passes the highest one.
  const { at, perPixel } = await calibrate(page, 'Left');
  await panel.getByRole('button', { name: 'Trace outline' }).click();
  const goal = [0, 0.2, 0.4, 0.6, 0.8, 1].map(arch);
  for (const p of [...goal, goal[0]]) await click(page, at(p));
  for (const i of [0, 5]) {
    await click(page, at(goal[i]));
    await panel.getByRole('checkbox', { name: 'Corner' }).check();
  }
  await expect(panel).toContainText('past your outermost point at the top.');
  await panel.getByRole('button', { name: 'Add point at the top' }).click();
  await expect(panel).not.toContainText('outermost point at the top');
  await expect(panel.getByRole('status', { name: 'Selected point' })).toHaveText('Point 4 of 7');
  await panel.getByLabel('Outline point X in millimetres').fill('0');
  await panel.getByLabel('Outline point Z in millimetres').fill(String(tall));

  // The length fits. The height is 100 mm short, counted from the ground and not from the floor.
  const row = (name: string) => panel.getByRole('row', { name: new RegExp(`^${name}`) }).getByRole('cell');
  expect(Math.abs(Number((await row('Length').nth(0).textContent())!) - 2 * SHEET.a)).toBeLessThan(2 * perPixel);
  await expect(row('Length').nth(2)).not.toHaveClass('warn');
  await expect(row('Height')).toHaveText([String(tall), String(tall + 100), '\u2212100']);
  await expect(row('Height').nth(2)).toHaveClass('warn');
});

test('a scale corrected halfway gives a right outline', async ({ page }) => {
  test.setTimeout(90_000);
  const panel = await open(page, 'Halfway');
  await calibrate(page, 'Left');
  const scale = async (millimetres: number) => {
    await panel.getByLabel('Distance from A to B in millimetres').fill(String(millimetres));
    await panel.getByRole('button', { name: 'Set scale' }).click();
    await page.getByRole('button', { name: 'Fit', exact: true }).click();
  };
  const trace = panel.getByRole('button', { name: /^(Trace|Edit) outline$/ });
  const goal = Array.from({ length: 8 }, (_, i) => arch(i / 7));
  await scale(300 * SHEET.scale); // Half of the true distance, by mistake.
  await trace.click();
  let map = await screen(page, 'left');
  for (const p of goal.slice(0, 4)) await click(page, map.at(p));
  await trace.click();
  await scale(600 * SHEET.scale);
  await expect(panel).toContainText('after 4 points were placed on it.');

  // The rest is placed right: three by clicking, one by typing.
  await trace.click();
  map = await screen(page, 'left');
  for (const p of goal.slice(4, 7)) await click(page, map.at(p));
  await panel.getByRole('button', { name: 'Add point' }).click();
  await panel.getByLabel('Outline point X in millimetres').fill(String(goal[7][0].toFixed(2)));
  await panel.getByLabel('Outline point Z in millimetres').fill(String(goal[7][1].toFixed(2)));
  await expect(panel).toContainText('after 4 points were placed on it.');
  await panel.getByRole('button', { name: 'Close line' }).click();
  const before = await read(page);
  await panel.getByRole('button', { name: 'Move them with the drawing' }).click();
  await expect(panel).not.toContainText('placed on it.');
  const after = await read(page);
  expect(after.points.slice(4)).toEqual(before.points.slice(4));
  after.points.forEach((p, i) => {
    // The first four were clicked at half the size, so a screen pixel counted no more than now.
    expect(Math.hypot(p[0] - goal[i][0], p[1] - goal[i][1]), `point ${i + 1}`).toBeLessThan(2 * map.perPixel);
  });

  // The other choice leaves everything and ends the notice.
  await panel.getByRole('button', { name: 'Undo' }).click();
  await expect(panel).toContainText('after 4 points were placed on it.');
  await panel.getByRole('button', { name: 'Keep the millimetres' }).click();
  await expect(panel).not.toContainText('placed on it.');
  expect(await read(page)).toEqual(before);
});

test('a point deleted while it is held does not hand the mouse to the next one', async ({ page }) => {
  const panel = await open(page, 'Held');
  const { at } = await calibrate(page, 'Left');
  await panel.getByRole('button', { name: 'Trace outline' }).click();
  const goal = [0, 0.25, 0.5, 0.75, 1].map(arch);
  for (const p of [...goal, goal[0]]) await click(page, at(p));
  const before = await read(page);
  const box = (await page.locator('canvas').boundingBox())!;
  const [x, y] = [box.x + at(goal[2])[0], box.y + at(goal[2])[1]];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 20, y + 20, { steps: 3 });
  await page.keyboard.press('Delete');
  await expect(panel.getByRole('status', { name: 'Outline state' })).toContainText('4 points');
  await page.mouse.move(x + 60, y + 60, { steps: 3 });
  await page.mouse.up();
  expect((await read(page)).points).toEqual(before.points.filter((_, i) => i !== 2));
});

test('the left half traced in the plan measures right', async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1700, height: 1900 });
  const panel = await open(page, 'Plan');
  await page.getByRole('button', { name: 'Top', exact: true }).click();
  await panel
    .locator('input[type=file]')
    .setInputFiles({ name: 'invented.png', mimeType: 'image/png', buffer: await planSheet(page) });
  const type = (name: string, value: number) => panel.getByLabel(name).fill(String(value));
  for (const [mark, x] of [['A', 100], ['B', 500]] as const) {
    await type(`Point ${mark} X in pixels`, x);
    await type(`Point ${mark} Y in pixels`, 1150);
  }
  await type('Distance from A to B in millimetres', 400 * SHEET.scale);
  await panel.getByRole('button', { name: 'Set scale' }).click();
  await type('Point A X in millimetres', (600 - 1150) * SHEET.scale);
  await type('Point A Y in millimetres', (300 - 100) * SHEET.scale);
  await panel.getByRole('button', { name: 'Over' }).click();
  await panel.getByRole('slider', { name: 'Opacity' }).fill('1');
  await page.getByRole('button', { name: 'Fit', exact: true }).click();
  const { from, zoom } = await squares(page, 500);
  expect(SHEET.scale / zoom).toBeLessThan(SHEET.scale);
  const at = (p: Pair) => from(planPixel(p), [50, 1180]);

  await expect(panel).toContainText('In this view it is on the left.');
  await panel.getByRole('button', { name: 'Trace outline' }).click();
  const state = panel.getByRole('status', { name: 'Outline state' });
  const goal = Array.from({ length: 17 }, (_, i) => flank(i / 16));
  // A point on the wrong half is named.
  await click(page, at(goal[0]));
  await click(page, at([goal[1][0], -goal[1][1]]));
  await expect(state).toHaveText('Point 2 is on the right half. Trace the left half only.');
  await panel.getByRole('button', { name: 'Undo' }).click();
  for (const p of goal.slice(1)) await click(page, at(p));
  await expect(state).toHaveText('The line is not finished yet.');
  await click(page, at(goal[16])); // The last point finishes the line.
  await expect(state).toContainText('17 points, 0 corners.');
  await expect(state).toContainText('mm wide.');
  const got = await read(page, 'Y');
  got.points.forEach((p, i) => {
    expect(Math.hypot(p[0] - goal[i][0], p[1] - goal[i][1]), `point ${i + 1}`).toBeLessThan(SHEET.scale);
  });
  expect([got.points[0][1], got.points[16][1]]).toEqual([0, 0]); // On the centre plane exactly.
  const truth = Array.from({ length: 501 }, (_, i) => flank(i / 500));
  const off = (points: Pair[]) => {
    const line = halfWidths({ points, corners: [], closed: false });
    return Math.max(...truth.map((p) => distance(p, line)));
  };
  expect(off(got.points)).toBeLessThan(off(goal) + SHEET.scale);

  // Both halves are drawn, and both lie on the drawing.
  await page.keyboard.press('Escape');
  await page.mouse.move(0, 0);
  const violet = await pixels(page, await page.locator('canvas').screenshot(), 'violet');
  const middle = at([0, 0])[0];
  for (const side of [-1, 1]) expect(violet.filter(([x]) => (x - middle) * side > 100).length).toBeGreaterThan(300);
  const drawn = [...truth, ...truth.map(([x, y]): Pair => [x, -y]).reverse()].map(at);
  expect(Math.max(...violet.map(([x, y]) => distance([x + 0.5, y + 0.5], drawn)))).toBeLessThan(8);

  // A finished line goes on after the last point, and the view from below shows the same outline.
  await panel.getByRole('button', { name: 'Edit outline' }).click();
  await panel.getByRole('button', { name: 'Continue line' }).click();
  await expect(state).toHaveText('The line is not finished yet.');
  await panel.getByRole('button', { name: 'Undo' }).click();
  await expect(state).toContainText('17 points');
  await page.getByRole('button', { name: 'Under', exact: true }).click();
  await expect(panel.getByRole('heading', { name: /^Plan outline/ })).toBeVisible();
  await panel.getByRole('button', { name: 'Edit outline' }).click();
  expect(await read(page, 'Y')).toEqual(got);

  // The side outline is another one.
  await page.getByRole('button', { name: 'Left', exact: true }).click();
  await expect(panel).not.toContainText('17 points');
});

test('nothing typed is lost while a replaced drawing is still being read', async ({ page }) => {
  // The second picture takes a while, as a large file does.
  await page.addInitScript(() => {
    const read = window.createImageBitmap.bind(window) as (file: Blob) => Promise<ImageBitmap>;
    let count = 0;
    window.createImageBitmap = (async (file: Blob) => {
      if (++count === 2) await new Promise((done) => setTimeout(done, 1500));
      return read(file);
    }) as typeof window.createImageBitmap;
  });
  const panel = await open(page, 'Replace');
  await page.getByRole('button', { name: 'Left', exact: true }).click();
  const file = { name: 'invented.png', mimeType: 'image/png', buffer: await sheet(page, 'left') };
  await panel.locator('input[type=file]').setInputFiles(file);
  await panel.getByLabel('Point A X in pixels').fill('10');
  await panel.locator('input[type=file]').setInputFiles(file);
  await expect(panel).toContainText('Reading the drawing…');
  await expect(panel.getByLabel('Point A X in pixels')).toBeDisabled();
  await panel.getByLabel('Point A X in pixels').fill('300'); // Waits until it can be typed in.
  await expect(panel).not.toContainText('Reading the drawing…');
  await panel.getByLabel('Point A Y in pixels').fill('470');
  await expect(panel.getByLabel('Point A X in pixels')).toHaveValue('300');
});

/** Four points of the arch, closed with corners at the ends. */
async function traceArch(page: Page, at: (p: Pair) => Pair) {
  const panel = page.getByRole('complementary', { name: 'Drawing' });
  await panel.getByRole('button', { name: 'Trace outline' }).click();
  const goal = [0, 0.3, 0.6, 1].map(arch);
  for (const p of [...goal, goal[0]]) await click(page, at(p));
  await expect(panel.getByRole('status', { name: 'Outline state' })).toContainText('4 points');
}
const snapshot = async (page: Page) =>
  (await page.request.get(`/v1/projects/${page.url().split('/').pop()}/snapshot`)).json();

test('a saved outline is there again, and so is the place of its drawing', async ({ page }) => {
  test.setTimeout(120_000);
  const panel = await open(page, 'Saved');
  const { at } = await calibrate(page, 'Left', true);
  const save = panel.getByRole('button', { name: 'Save outline' });
  await panel.getByRole('button', { name: 'Trace outline' }).click();
  await click(page, at(arch(0)));
  await expect(save).toBeDisabled(); // Not a finished outline.
  await panel.getByRole('button', { name: 'Undo' }).click();
  await panel.getByRole('button', { name: 'Trace outline' }).click();
  await traceArch(page, at);
  const traced = await read(page);
  expect((await snapshot(page)).revision).toBe(0); // Nothing is saved without being asked.
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');
  await expect(panel).not.toContainText('Not saved');
  await expect(save).toHaveCount(0);
  const { outlines } = await snapshot(page);
  expect(outlines).toHaveLength(1);
  expect(outlines[0]).toMatchObject({ slug: 'side-outline', view: 'side', use: 'silhouette', closed: true, corners: [] });
  expect(outlines[0].drawing).toMatchObject({ view: 'left', mm_per_pixel: SHEET.scale, quarter_turns: 1 });
  expect(JSON.stringify(outlines)).not.toContain('invented.png'); // Not even the name of the file is stored.

  // Leaving does not ask any more. After a restart everything is as it was.
  await page.reload();
  await page.getByRole('button', { name: 'Drawing' }).click();
  await page.getByRole('button', { name: 'Left', exact: true }).click();
  await panel.getByRole('button', { name: 'Edit outline' }).click();
  expect(await read(page)).toEqual(traced);
  await expect(panel).not.toContainText('Not saved');
  await panel
    .locator('input[type=file]')
    .setInputFiles({ name: 'other-name.png', mimeType: 'image/png', buffer: await sheet(page, 'left', true) });
  await expect(panel.getByRole('status', { name: 'Drawing accuracy' })).toHaveText(`1 px is ${SHEET.scale} mm.`);
  await panel.getByRole('button', { name: 'Over' }).click();
  await panel.getByRole('slider', { name: 'Opacity' }).fill('1');
  await page.getByRole('button', { name: 'Fit', exact: true }).click();
  const again = await screen(page, 'left');
  await panel.getByRole('button', { name: 'Edit outline' }).click();
  for (const [i, p] of traced.points.entries()) {
    await click(page, again.at(p)); // Each point is where the drawing shows it.
    await expect(panel.getByRole('status', { name: 'Selected point' })).toHaveText(`Point ${i + 1} of 4`);
  }

  // A change is one more revision of the same outline. The earlier one can still be seen, but not edited.
  await panel.getByLabel('Outline point Z in millimetres').fill('260');
  await expect(panel).toContainText('Not saved');
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 2');
  const later = (await snapshot(page)).outlines;
  expect(later).toHaveLength(1);
  expect(later[0].outline_id).toBe(outlines[0].outline_id);
  expect(later[0].points[3][1]).toBe(260);
  await page.getByRole('tab', { name: 'Revisions' }).click();
  await expect(page.getByRole('tabpanel')).toContainText('Save outline');

  // Clearing removes nothing from the project until the person says so.
  await panel.getByRole('button', { name: 'Clear outline' }).click();
  await expect(panel).toContainText('The project still has this outline.');
  expect((await snapshot(page)).revision).toBe(2);
  await panel.getByRole('button', { name: 'Remove from project' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 3');
  expect((await snapshot(page)).outlines).toEqual([]);
});

test('a plan outline traced from the tail is saved from the nose, and does not change here', async ({ page }) => {
  const panel = await open(page, 'Plan saved');
  await page.getByRole('button', { name: 'Top', exact: true }).click();
  await panel
    .locator('input[type=file]')
    .setInputFiles({ name: 'invented.png', mimeType: 'image/png', buffer: await planSheet(page) });
  for (const [name, value] of [
    ['Point A X in pixels', 100], ['Point A Y in pixels', 1150], ['Point B X in pixels', 500], ['Point B Y in pixels', 1150],
    ['Distance from A to B in millimetres', 1600],
  ] as const) await panel.getByLabel(name).fill(String(value));
  await panel.getByRole('button', { name: 'Set scale' }).click();
  await panel.getByLabel('Point A X in millimetres').fill('-2200');
  await panel.getByLabel('Point A Y in millimetres').fill('800');
  await panel.getByRole('button', { name: 'Trace outline' }).click();
  const goal = [1, 0.7, 0.4, 0].map(flank);
  for (const [x, y] of goal) {
    await panel.getByRole('button', { name: 'Add point' }).click();
    await panel.getByLabel('Outline point X in millimetres').fill(x.toFixed(2));
    await panel.getByLabel('Outline point Y in millimetres').fill(Math.abs(y).toFixed(2));
  }
  await panel.getByRole('button', { name: 'Finish line' }).click();
  const before = await read(page, 'Y');
  await panel.getByRole('button', { name: 'Save outline' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');
  await expect(panel).not.toContainText('Not saved');
  expect(await read(page, 'Y')).toEqual(before);
  const [saved] = (await snapshot(page)).outlines;
  expect(saved).toMatchObject({ view: 'plan', closed: false });
  expect(saved.points).toEqual([...before.points].reverse());
});

test('two windows never overwrite each other without asking', async ({ page, context }) => {
  test.setTimeout(120_000);
  const panel = await open(page, 'Two windows');
  const { at } = await calibrate(page, 'Left');
  await traceArch(page, at);
  await panel.getByRole('button', { name: 'Save outline' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');

  const other = await context.newPage();
  await other.goto(page.url());
  await other.getByRole('button', { name: 'Drawing' }).click();
  await other.getByRole('button', { name: 'Left', exact: true }).click();
  const theirs = other.getByRole('complementary', { name: 'Drawing' });
  const type = async (of: typeof panel, index: number, z: number) => {
    const next = of.getByRole('button', { name: 'Next point' });
    if (!(await next.isVisible())) await of.getByRole('button', { name: 'Edit outline' }).click();
    const chosen = of.getByRole('status', { name: 'Selected point' });
    await next.click();
    while (!(await chosen.textContent())!.startsWith(`Point ${index} of`)) await next.click();
    await of.getByLabel('Outline point Z in millimetres').fill(String(z));
  };
  await type(theirs, 2, 1111);
  await type(panel, 3, 1222);
  await theirs.getByRole('button', { name: 'Save outline' }).click();
  await expect(other.getByTestId('revision')).toHaveText('Revision 2');

  // This window learns of it when it saves, or before.
  await panel.getByRole('button', { name: 'Save outline' }).click();
  await expect(panel).toContainText('Somebody else saved another version of this outline');
  await expect(panel.getByRole('button', { name: 'Save outline' })).toHaveCount(0);
  expect((await snapshot(page)).outlines[0].points[1][1]).toBe(1111);
  await panel.getByRole('button', { name: 'Use the saved version' }).click();
  await expect(panel).not.toContainText('Not saved');
  expect((await read(page)).points[1][1]).toBe(1111);
  // Undo brings back the own version, which can then be saved over the other one on purpose.
  await panel.getByRole('button', { name: 'Undo' }).click();
  await expect(panel).toContainText('Not saved');
  await expect(panel.getByRole('alert')).toHaveCount(0);
  expect((await read(page)).points[2][1]).toBe(1222);
  await panel.getByRole('button', { name: 'Save outline' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 3');
  const [{ points }] = (await snapshot(page)).outlines;
  expect([points[1][1] === 1111, points[2][1]]).toEqual([false, 1222]);

  // A window without changes of its own just follows.
  await other.getByRole('button', { name: 'Refresh' }).click();
  await expect(other.getByTestId('revision')).toHaveText('Revision 3');
  await expect(theirs).not.toContainText('Not saved');
  expect((await read(other)).points[2][1]).toBe(1222);
});

test('work that goes on during a slow save is kept, and is nobody else\'s', async ({ page }) => {
  const panel = await open(page, 'Slow save');
  const { at } = await calibrate(page, 'Left');
  await traceArch(page, at);
  let go = () => {};
  const held = new Promise<void>((done) => (go = done));
  await page.route('**/commands', async (route) => {
    await held;
    await route.continue();
  });
  await panel.getByRole('button', { name: 'Save outline' }).click();
  await panel.getByRole('button', { name: 'Next point' }).click();
  await panel.getByLabel('Outline point Z in millimetres').fill('270');
  await expect(panel.getByRole('button', { name: 'Save outline' })).toBeDisabled();
  go();
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');
  await expect(panel).toContainText('Not saved');
  await expect(panel).not.toContainText('Somebody else');
  await panel.getByRole('button', { name: 'Save outline' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 2');
  expect((await snapshot(page)).outlines[0].points.flat()).toContain(270);
});

test('a lost answer does not save twice, and a refusal says why', async ({ page }) => {
  test.setTimeout(90_000);
  const panel = await open(page, 'Lost answer');
  const { at } = await calibrate(page, 'Left');
  await traceArch(page, at);
  const save = panel.getByRole('button', { name: 'Save outline' });

  // The service saves, but the answer never arrives.
  await page.route('**/commands', async (route) => {
    await route.fetch();
    await route.abort();
  });
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');
  await expect(panel).not.toContainText('Not saved');
  await page.unroute('**/commands');

  // Nothing reaches the service.
  await panel.getByRole('button', { name: 'Next point' }).click();
  await panel.getByLabel('Outline point X in millimetres').fill('2150');
  await page.route('**/commands', (route) => route.abort());
  await save.click();
  await expect(panel.getByRole('alert')).toContainText('It is not certain that this was saved. Try again.');
  await expect(panel).toContainText('Not saved');
  await page.unroute('**/commands');

  // The service refuses a line that the window let through. Only the reason of this command is shown.
  await page.route('**/commands', async (route) => {
    const data = route.request().postDataJSON();
    data.args.points = [[0, 0], [500, 500], [500, 0], [0, 500]];
    data.args.corners = [0, 1, 2, 3];
    await route.fulfill({ response: await route.fetch({ postData: JSON.stringify(data) }) });
  });
  await save.click();
  await expect(panel.getByRole('alert')).toHaveText('The line crosses itself near (250, 250)');
  await page.unroute('**/commands');
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 2');
  await expect(panel.getByRole('alert')).toHaveCount(0);
});

test('an earlier revision shows its own outline and cannot be edited', async ({ page }) => {
  const panel = await open(page, 'Earlier');
  const { at } = await calibrate(page, 'Left');
  await traceArch(page, at);
  await panel.getByRole('button', { name: 'Save outline' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');
  await panel.getByRole('button', { name: 'Clear outline' }).click();
  await panel.getByRole('button', { name: 'Remove from project' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 2');
  const violet = async () => (await pixels(page, await page.locator('canvas').screenshot(), 'violet')).length;
  expect(await violet()).toBe(0);
  await page.getByRole('tab', { name: 'Revisions' }).click();
  await page.getByRole('tabpanel').getByRole('button', { name: 'View revision 1' }).click();
  await expect(panel).toContainText('As it was saved in this revision.');
  await expect.poll(violet).toBeGreaterThan(200);
  await expect(panel.getByRole('button', { name: /outline$/ })).toHaveCount(0);
});

/** A command of somebody else, on the latest revision. */
async function command(page: Page, operation: string, args: object, schema_version = '1.3') {
  const { project_id, revision } = await snapshot(page);
  const reply = await page.request.post(`/v1/projects/${project_id}/commands`, {
    headers: { origin: new URL(page.url()).origin },
    data: { schema_version, project_id, base_revision: revision, idempotency_key: crypto.randomUUID(), operation, args },
  });
  expect(reply.ok(), await reply.text()).toBe(true);
}
/** Selects the first point and types its height. */
async function lift(page: Page, z: number) {
  const panel = page.getByRole('complementary', { name: 'Drawing' });
  await panel.getByRole('button', { name: 'Next point' }).click();
  await panel.getByLabel('Outline point Z in millimetres').fill(String(z));
}
const OTHER = { slug: 'other-side', view: 'side', use: 'silhouette', closed: true, points: [[0, 0], [900, 0], [900, 700]], corners: [0, 1, 2], provenance: 'Invented' };

test('an outline that somebody removed never turns into another one', async ({ page }) => {
  test.setTimeout(90_000);
  const panel = await open(page, 'Removed');
  const { at } = await calibrate(page, 'Left');
  await traceArch(page, at);
  const save = panel.getByRole('button', { name: 'Save outline' });
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');
  const [mine] = (await snapshot(page)).outlines;
  const other = { ...OTHER, outline_id: crypto.randomUUID() };
  await command(page, 'define_outline', other);
  await command(page, 'remove_outline', { outline_id: mine.outline_id });

  // Without changes of its own the window still says so, and keeps showing the line.
  const before = await read(page);
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 3');
  await expect(panel).toContainText('Somebody else removed this outline from the project.');
  await expect(panel).toContainText('Not saved');
  expect(await read(page)).toEqual(before);
  await lift(page, 333);
  await panel.getByRole('button', { name: 'Keep mine' }).click();
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 4');
  await expect(panel).not.toContainText('Not saved');
  const { outlines } = await snapshot(page);
  expect(outlines).toHaveLength(2);
  expect(outlines.find((o: { slug: string }) => o.slug === 'other-side')).toMatchObject(other);
  expect(outlines.find((o: { slug: string }) => o.slug === 'side-outline').points.flat()).toContain(333);

  // Only an empty editor takes another one, and then the panel names it.
  await panel.getByRole('button', { name: 'Clear outline' }).click();
  await panel.getByRole('button', { name: 'Remove from project' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 5');
  await expect(panel).toContainText('This is other-side.');
  await expect(panel).not.toContainText('Not saved');
});

test('a refresh that fails after a save brings no old line back', async ({ page }) => {
  test.setTimeout(90_000);
  const panel = await open(page, 'Failed refresh');
  const { at } = await calibrate(page, 'Left');
  await traceArch(page, at);
  const save = panel.getByRole('button', { name: 'Save outline' });
  for (const z of [null, 345]) {
    if (z !== null) await lift(page, z);
    const before = await read(page);
    await page.route('**/snapshot*', (route) => route.abort());
    await save.click();
    await expect(panel).not.toContainText('Not saved');
    expect(await read(page)).toEqual(before);
    await page.unroute('**/snapshot*');
    await page.getByRole('button', { name: 'Refresh' }).click();
    await expect(page.getByTestId('revision')).toHaveText(z === null ? 'Revision 1' : 'Revision 2');
    await expect(panel).not.toContainText('Not saved');
    expect(await read(page)).toEqual(before);
    await expect(panel.getByRole('button', { name: 'Undo' })).toBeEnabled();
  }
});

test('an own save whose answer is lost is not called somebody else\'s', async ({ page }) => {
  const panel = await open(page, 'Own save');
  const { at } = await calibrate(page, 'Left');
  await traceArch(page, at);
  const save = panel.getByRole('button', { name: 'Save outline' });
  await page.route('**/commands', async (route) => {
    await route.fetch();
    await route.abort();
  });
  await page.route('**/snapshot*', (route) => route.abort());
  await save.click();
  await expect(panel.getByRole('alert')).toContainText('It is not certain that this was saved.');
  await page.unroute('**/commands');
  await page.unroute('**/snapshot*');
  await lift(page, 444);
  await save.click(); // On the old revision, so the service refuses it.
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');
  await expect(panel).not.toContainText('Somebody else');
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 2');
  expect((await snapshot(page)).outlines[0].points[0][1]).toBe(444);
});

test('a new place of the drawing alone can be saved', async ({ page }) => {
  const panel = await open(page, 'New place');
  const { at } = await calibrate(page, 'Left');
  await traceArch(page, at);
  const save = panel.getByRole('button', { name: 'Save outline' });
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');
  const [was] = (await snapshot(page)).outlines;
  await panel.getByRole('button', { name: 'Edit outline' }).click(); // Ends editing.
  await panel.getByRole('button', { name: 'Turn 90° left' }).click();
  await panel.getByRole('button', { name: 'Keep the millimetres' }).click();
  await expect(panel).toContainText('Not saved');

  // A command that never arrives must not count as saved because the points are the same.
  await page.route('**/commands', (route) => route.abort());
  await save.click();
  await expect(panel.getByRole('alert')).toContainText('It is not certain that this was saved.');
  await page.unroute('**/commands');
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 2');
  await expect(panel).not.toContainText('Not saved');
  const [now] = (await snapshot(page)).outlines;
  expect(now.points).toEqual(was.points);
  expect(now.drawing.quarter_turns).not.toBe(was.drawing.quarter_turns);
});

/** Traces a closed line and leaves the last press on its first point. */
async function trace(page: Page, points: Pair[], at: (p: Pair) => Pair) {
  await page.getByRole('complementary', { name: 'Drawing' }).getByRole('button', { name: 'Trace opening' }).click();
  for (const p of [...points, points[0]]) await click(page, at(p));
}
const [WINDOW, DOOR]: Pair[][] = [[[600, 900], [600, 1200], [100, 1250], [0, 900]], [[-200, 400], [-200, 850], [-900, 850], [-900, 400]]];

test('several openings are traced, named, saved, changed and removed beside the side outline', async ({ page }) => {
  test.setTimeout(120_000);
  const panel = await open(page, 'Openings');
  const { at } = await calibrate(page, 'Left');
  await traceArch(page, at);
  await panel.getByRole('button', { name: 'Save outline' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');
  const list = panel.getByRole('list');
  const save = panel.getByRole('button', { name: 'Save opening' });
  const name = panel.getByRole('textbox', { name: 'Name', exact: true });

  await panel.getByRole('button', { name: 'Add opening' }).click();
  await expect(list.getByRole('button', { pressed: true })).toHaveText('opening');
  await name.fill('Side window');
  await expect(name).toHaveValue('side-window');
  await trace(page, WINDOW, at);
  await expect(panel).toContainText('It cuts through both sides of the vehicle.');
  await expect(panel.getByRole('status', { name: 'Outline state' })).toContainText(/^4 points, 0 corners\. \d+ × \d+ mm\.$/);
  for (const [bad, why] of [['', 'Give the line a name.'], ['a--b', 'Use small letters and numbers'], ['side-outline', 'Another outline has this name.']]) {
    await name.fill(bad);
    await expect(panel).toContainText(why);
    await expect(save).toBeDisabled();
  }
  await name.fill('window');

  // A second one is traced while the first is not saved yet. Both are kept.
  await panel.getByRole('button', { name: 'Add opening' }).click();
  await name.fill('door');
  await trace(page, DOOR, at);
  await expect(list).toHaveText('Side outlinewindowNot saveddoor');
  await save.click();
  await expect(page.getByTestId('notice')).toHaveText('Saved the opening door in revision 2.');
  await list.getByRole('button', { name: 'window' }).click();
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 3');
  const [body, door, first] = (await snapshot(page)).outlines;
  expect([body.slug, door.slug, first.slug]).toEqual(['side-outline', 'door', 'window']);
  expect(first).toMatchObject({ view: 'side', use: 'opening', closed: true, x: null, drawing: { view: 'left' } });
  first.points.forEach((p: Pair, i: number) => p.forEach((v, k) => expect(Math.abs(v - WINDOW[i][k])).toBeLessThan(12)));

  // Everything is there again after a restart, and a new name alone is a change.
  await page.reload();
  await page.getByRole('button', { name: 'Drawing' }).click();
  await page.getByRole('button', { name: 'Right', exact: true }).click();
  await expect(list).toHaveText('Side outlinedoorwindow');
  await expect(list.getByRole('button', { pressed: true })).toHaveText('Side outline');
  await list.getByRole('button', { name: 'door' }).click();
  await name.fill('front-door');
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 4');
  expect((await snapshot(page)).outlines[1]).toEqual({ ...door, slug: 'front-door' });

  await panel.getByRole('button', { name: 'Delete opening' }).click();
  await panel.getByRole('button', { name: 'Remove from project' }).click();
  await expect(page.getByTestId('notice')).toHaveText('Removed the opening front-door in revision 5.');
  await list.getByRole('button', { name: 'Side outline' }).click();
  await expect(list).toHaveText('Side outlinewindow');
  expect((await snapshot(page)).outlines.map((o: { slug: string }) => o.slug)).toEqual(['side-outline', 'window']);
});

for (const view of ['Rear', 'Front'] as const) {
  test(`the left half traced from the ${view.toLowerCase()} is saved the right way round`, async ({ page }) => {
    test.setTimeout(120_000);
    const kind = view.toLowerCase();
    await page.setViewportSize({ width: 1700, height: 1300 });
    const panel = await open(page, `End ${kind}`);
    const type = (name: string, value: number) => panel.getByLabel(name).fill(String(value));
    const lay = async () => {
      await panel.locator('input[type=file]').setInputFiles({ name: 'invented.png', mimeType: 'image/png', buffer: await endSheet(page, view) });
    };
    const look = async () => {
      await panel.getByRole('button', { name: 'Over' }).click();
      await panel.getByRole('slider', { name: 'Opacity' }).fill('1');
      await page.getByRole('button', { name: 'Fit', exact: true }).click();
      const { from, zoom } = await squares(page, 500);
      expect(SHEET.scale / zoom).toBeLessThan(SHEET.scale);
      return (p: Pair) => from(endPixel(p, view), [50, 470]);
    };
    await page.getByRole('button', { name: view, exact: true }).click();
    await lay();
    for (const [mark, x] of [['A', 100], ['B', 500]] as const) {
      await type(`Point ${mark} X in pixels`, x);
      await type(`Point ${mark} Y in pixels`, 450);
    }
    await type('Distance from A to B in millimetres', 400 * SHEET.scale);
    await panel.getByRole('button', { name: 'Set scale' }).click();
    await type('Point A Y in millimetres', view === 'Rear' ? 800 : -800);
    await type('Point A Z in millimetres', (END.origin[1] - 450) * SHEET.scale);
    const at = await look();

    const side = view === 'Rear' ? 'left' : 'right';
    await expect(panel).toContainText(`The left side of the vehicle is on the ${side} of this view.`);
    await expect(panel).toContainText('Go without mirrors');
    await panel.getByRole('button', { name: 'Trace outline' }).click();
    const state = panel.getByRole('status', { name: 'Outline state' });
    // Once from below and once from the roof. Both are saved upward.
    const goal = Array.from({ length: 13 }, (_, i) => rise((view === 'Rear' ? i : 12 - i) / 12));
    await click(page, at(goal[0]));
    // Someone who goes round the whole outline, or takes the wrong half, is told at once.
    await click(page, at([-goal[1][0], goal[1][1]]));
    await expect(state).toHaveText('Point 2 is on the right half. Trace the left half only.');
    await panel.getByRole('button', { name: 'Undo' }).click();
    for (const p of goal.slice(1, 12)) await click(page, at(p));
    if (view === 'Rear') {
      // A line that stops at the edge of the roof.
      await panel.getByRole('button', { name: 'Finish line' }).click();
      await expect(panel).toContainText('mm beside the middle at the top. Continue it to the middle of the roof.');
      await panel.getByRole('button', { name: 'Continue line' }).click();
    }
    await click(page, at(goal[12]));
    await expect(state).toHaveText('The line is not finished yet.');
    await click(page, at(goal[12])); // The last point finishes the line.
    await expect(state).toHaveText(/^13 points, 0 corners\. 1,?\d{3} mm wide, top 1,?\d{3} mm above the ground\.$/);
    await expect(panel).not.toContainText('beside the middle');
    await expect(panel).not.toContainText('flat underside. A build');
    await expect(panel).toContainText(
      view === 'Rear' ? 'Without a front outline, a build sets the width of the body by this line' : 'A build sets the width of the body by this line',
    );
    const got = await read(page, 'Z', 'Y');
    got.points.forEach((p, i) => {
      expect(Math.hypot(p[0] - goal[i][0], p[1] - goal[i][1]), `point ${i + 1}`).toBeLessThan(SHEET.scale);
    });
    await panel.getByRole('button', { name: 'Save outline' }).click();
    await expect(page.getByTestId('notice')).toHaveText(`Saved the ${kind} outline in revision 1.`);
    const [saved] = (await snapshot(page)).outlines;
    expect(saved).toMatchObject({ slug: `${kind}-outline`, view: kind, use: 'silhouette', closed: false, drawing: { view: kind } });
    // The panel shows two decimals.
    const kept = saved.points.map((p: Pair) => p.map((v) => Number(v.toFixed(2))));
    expect(kept).toEqual(view === 'Rear' ? got.points : [...got.points].reverse());
    expect(Math.min(...saved.points.map((p: Pair) => p[0]))).toBe(0); // Left of the vehicle is Y above zero.
    expect(saved.points[0][1]).toBeLessThan(saved.points[12][1]);

    // Opened again, each point lies on the drawing where it was clicked.
    await page.reload();
    await page.getByRole('button', { name: 'Drawing' }).click();
    await page.getByRole('button', { name: view, exact: true }).click();
    await expect(panel.getByRole('heading', { name: `${view} outline` })).toBeVisible();
    await lay();
    await expect(panel.getByRole('status', { name: 'Drawing accuracy' })).toHaveText(`1 px is ${SHEET.scale} mm.`);
    const again = await look();
    await panel.getByRole('button', { name: 'Edit outline' }).click();
    for (const i of [0, 4, 9, 12]) {
      await click(page, again(saved.points[i]));
      await expect(panel.getByRole('status', { name: 'Selected point' })).toHaveText(`Point ${i + 1} of 13`);
    }
    await expect(panel).not.toContainText('Not saved');

    // The other view has an outline of its own, and says which of the two counts.
    await page.getByRole('button', { name: view === 'Rear' ? 'Front' : 'Rear', exact: true }).click();
    await expect(panel).not.toContainText('13 points');
    if (view === 'Rear') {
      // Someone who traces the underside too learns that it costs the body.
      const [low] = saved.points as Pair[];
      const whole = { ...saved, outline_id: crypto.randomUUID(), slug: 'whole', view: 'front', points: [[0, low[1]], ...saved.points], corners: [1], drawing: null };
      await command(page, 'define_outline', whole, '1.6');
      await page.getByRole('button', { name: 'Refresh' }).click();
      await expect(panel).toContainText(/The line begins with \d{3} mm of flat underside\. A build can lose the whole body over that\./);
      return;
    }
    await command(page, 'define_outline', { ...saved, outline_id: crypto.randomUUID(), slug: 'rear-outline', view: 'rear', drawing: null }, '1.6');
    await page.getByRole('button', { name: 'Refresh' }).click();
    await expect(panel).toContainText('The front outline sets the width of the body. A build only measures how far the body is from this line');
  });
}

test('front and rear hold openings beside their outline, in Y and Z', async ({ page }) => {
  const panel = await open(page, 'Front');
  const base = { use: 'opening', closed: true, corners: [], provenance: 'Invented' };
  const glass: Pair[] = [[-600, 900], [600, 900], [450, 1300], [-450, 1300]];
  const lamp: Pair[] = [[500, 500], [700, 500], [700, 650]];
  await command(page, 'define_outline', { ...base, outline_id: crypto.randomUUID(), slug: 'windshield', view: 'front', points: glass });
  await command(page, 'define_outline', { ...base, outline_id: crypto.randomUUID(), slug: 'lamp', view: 'front', points: lamp });
  await command(page, 'define_outline', { ...base, outline_id: crypto.randomUUID(), slug: 'half', view: 'front', points: lamp.map(([y, z]) => [y - 500, z + 500]) });
  await page.getByRole('button', { name: 'Refresh' }).click();
  await page.getByRole('button', { name: 'Rear', exact: true }).click();
  await expect(panel.getByRole('button', { name: 'windshield' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Front', exact: true }).click();
  const list = panel.getByRole('list');
  await expect(list).toHaveText('Front outlinewindshieldlamphalf');
  await expect(list.getByRole('button', { pressed: true })).toHaveText('Front outline');

  await list.getByRole('button', { name: 'windshield' }).click();
  await expect(panel.getByRole('status', { name: 'Outline state' })).toContainText('1200 × ');
  await panel.getByRole('button', { name: 'Edit opening' }).click();
  await panel.getByRole('button', { name: 'Next point' }).click();
  await expect(panel.getByLabel('Outline point Y in millimetres')).toHaveValue('-600');
  await expect(panel.getByLabel('Outline point Z in millimetres')).toHaveValue('900');
  await list.getByRole('button', { name: 'lamp' }).click();
  await expect(panel).toContainText('The same opening is cut on the other side.');
  await list.getByRole('button', { name: 'half' }).click();
  await expect(panel).toContainText('so it stands for both halves.');
  await expect(panel).not.toContainText('past the middle');
  await panel.getByRole('button', { name: 'Edit opening' }).click();
  await panel.getByRole('button', { name: 'Next point' }).click();
  await panel.getByLabel('Outline point Y in millimetres').fill('-6');
  await panel.getByLabel('Outline point Y in millimetres').press('Enter');
  await expect(panel).toContainText('so it stands for both halves.');
  await expect(panel).not.toContainText('past the middle');
  await panel.getByLabel('Outline point Y in millimetres').fill('-12');
  await panel.getByLabel('Outline point Y in millimetres').press('Enter');
  await expect(panel).toContainText(
    'Point 1 lies 12 mm past the middle, too far for a half. A build would make the opening too narrow.',
  );
  await expect(panel).not.toContainText('so it stands for both halves.');
});

test('an opening that somebody else removes or changes is not brought back', async ({ page }) => {
  const panel = await open(page, 'Others');
  const opening = { outline_id: crypto.randomUUID(), slug: 'hatch', view: 'side', use: 'opening', closed: true, points: [[0, 500], [400, 500], [400, 900]], corners: [], provenance: 'Invented' };
  await command(page, 'define_outline', opening);
  await page.getByRole('button', { name: 'Refresh' }).click();
  await page.getByRole('button', { name: 'Left', exact: true }).click();
  const list = panel.getByRole('list');
  await list.getByRole('button', { name: 'hatch' }).click();
  await panel.getByRole('textbox', { name: 'Name', exact: true }).fill('mine');
  await command(page, 'define_outline', { ...opening, slug: 'theirs' });
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(panel).toContainText('Somebody else saved another version of this opening while you changed yours.');
  await panel.getByRole('button', { name: 'Use the saved version' }).click();
  await expect(list).toHaveText('Side outlinetheirs');
  await command(page, 'remove_outline', { outline_id: opening.outline_id });
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(panel).toContainText('Somebody else removed this opening from the project.');
  await panel.getByRole('button', { name: 'Remove mine too' }).click();
  await expect(list).toHaveText('Side outlinetheirsDeleted');
  await list.getByRole('button', { name: 'Side outline' }).click();
  await expect(list).toHaveCount(0);
});

test('panel lines are traced open and closed, and belong to a part', async ({ page }) => {
  test.setTimeout(120_000);
  const panel = await open(page, 'Gaps');
  const { at } = await calibrate(page, 'Left');
  const list = panel.getByRole('list');
  const state = panel.getByRole('status', { name: 'Outline state' });
  const name = panel.getByRole('textbox', { name: 'Name', exact: true });
  const part = panel.getByRole('combobox', { name: 'Part' });
  const save = panel.getByRole('button', { name: 'Save line' });

  await panel.getByRole('button', { name: 'Add panel line' }).click();
  await expect(name).toHaveValue('panel-line');
  await part.selectOption('Front door');
  await expect(name).toHaveValue('front-door-line');
  await expect(panel).toContainText('each door is a front door');
  await panel.getByRole('button', { name: 'Trace line' }).click();
  await expect(panel).toContainText('Trace the middle of the gap.');
  for (const p of [...DOOR, DOOR[0]]) await click(page, at(p)); // The first point closes it.
  await expect(state).toContainText(/^4 points, 0 corners\. \d+ × \d+ mm\.$/);
  await expect(panel).toContainText('A build does not use panel lines yet.');
  await save.click();
  await expect(page.getByTestId('notice')).toHaveText('Saved the panel line front-door-line in revision 1.');

  // An open one ends at its last point. A second line for the same part is pointed out, and can still be saved.
  await panel.getByRole('button', { name: 'Add panel line' }).click();
  await part.selectOption('Front door');
  await expect(name).toHaveValue('front-door-line-2');
  await expect(panel).toContainText('The line front-door-line is for the same part in this view.');
  await panel.getByRole('button', { name: 'Trace line' }).click();
  for (const p of WINDOW) await click(page, at(p));
  await expect(state).toHaveText('The line is not finished yet.');
  await expect(save).toBeDisabled();
  await click(page, at(WINDOW[3]));
  await expect(state).toContainText('4 points');
  await expect(save).toBeEnabled();
  await part.selectOption('Hood');
  await expect(name).toHaveValue('hood-line');
  await expect(panel).not.toContainText('is for the same part');
  await panel.getByRole('button', { name: 'Undo' }).click();
  await expect(name).toHaveValue('front-door-line-2');
  await panel.getByRole('button', { name: 'Redo' }).click();
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 2');
  await expect(list).toHaveText('Side outlinefront-door-lineFront doorhood-lineHood');

  const saved = await snapshot(page);
  expect(saved.schema_version).toBe('1.6');
  const [door, hood] = saved.outlines;
  expect(door).toMatchObject({ slug: 'front-door-line', use: 'panel', panel: 'front_door', view: 'side', closed: true, drawing: { size_px: [SHEET.width, SHEET.height] } });
  expect(hood).toMatchObject({ slug: 'hood-line', use: 'panel', panel: 'hood', closed: false });
  expect(door.drawing).not.toHaveProperty('tilt_degrees'); // Nobody has said it, so it is not zero.

  // Both are there again after a restart, and a finished open line can go on.
  await page.reload();
  await page.getByRole('button', { name: 'Drawing' }).click();
  await page.getByRole('button', { name: 'Right', exact: true }).click();
  await list.getByRole('button', { name: 'hood-line' }).click();
  await expect(panel.getByRole('heading', { name: /^Panel line/ })).toContainText('Saved');
  await panel.getByRole('button', { name: 'Edit line' }).click();
  await panel.getByRole('button', { name: 'Continue line' }).click();
  await expect(state).toHaveText('The line is not finished yet.');
  await panel.getByRole('button', { name: 'Close line' }).click();
  await save.click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 3');
  expect((await snapshot(page)).outlines[1]).toEqual({ ...hood, closed: true });
});

test('what another tool saved with an outline stays when a person edits it', async ({ page }) => {
  const panel = await open(page, 'Kept');
  const drawing = {
    ...{ sha256: `sha256:${'c'.repeat(64)}`, view: 'left', mm_per_pixel: 4, position_mm: [0, 500], quarter_turns: 0 },
    ...{ size_px: [1200, 800], tilt_degrees: 1.5, tilt_error_degrees: 0.4 },
  };
  const line = {
    ...{ outline_id: crypto.randomUUID(), slug: 'door', view: 'side', use: 'panel', panel: 'rear_door', closed: true },
    ...{ points: DOOR, corners: [0, 2], accuracy_mm: 3, provenance: 'Another tool', drawing },
  };
  await command(page, 'define_outline', line, '1.6');
  const side = { ...OTHER, outline_id: crypto.randomUUID(), slug: 'side-outline', accuracy_mm: 5, drawing };
  await command(page, 'define_outline', side, '1.6');
  await page.getByRole('button', { name: 'Refresh' }).click();
  await page.getByRole('button', { name: 'Left', exact: true }).click();
  const read = async () => (await snapshot(page)).outlines;
  const [first, second] = await read();
  await expect(panel.getByRole('heading', { name: /^Side outline/ })).toContainText('Saved');

  // One point of the side outline changes, and nothing else but the accuracy of the old line.
  await panel.getByRole('button', { name: 'Edit outline' }).click();
  await lift(page, 25);
  await panel.getByRole('button', { name: 'Save outline' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 3');
  expect((await read())[1]).toEqual({ ...second, points: [[0, 25], ...second.points.slice(1)], accuracy_mm: null });

  // A new name keeps the line as it was measured.
  await panel.getByRole('list').getByRole('button', { name: 'door' }).click();
  await panel.getByRole('textbox', { name: 'Name', exact: true }).fill('rear-door');
  await panel.getByRole('button', { name: 'Save line' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 4');
  expect((await read())[0]).toEqual({ ...first, slug: 'rear-door' });

  // The tilt can be seen, corrected and taken away. Empty is not zero.
  const [tilt, error] = ['Tilt of the drawing in degrees', 'Accuracy of the tilt in degrees'].map((each) => panel.getByLabel(each));
  await expect(tilt).toHaveValue('1.5');
  await expect(error).toHaveValue('0.4');
  await tilt.fill('20');
  await expect(tilt).toHaveAttribute('aria-invalid', 'true');
  await expect(panel.getByRole('button', { name: 'Save line' })).toHaveCount(0);
  await tilt.fill('-2,5');
  await panel.getByRole('button', { name: 'Save line' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 5');
  expect((await read())[0].drawing).toEqual({ ...first.drawing, tilt_degrees: -2.5 });
  await tilt.fill('');
  await expect(error).toBeDisabled();
  await expect(error).toHaveValue('');
  await panel.getByRole('button', { name: 'Save line' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 6');
  const { tilt_degrees: _, tilt_error_degrees: __, ...rest } = first.drawing;
  expect((await read())[0].drawing).toEqual(rest);
});

test('a panel line from the front is the left half', async ({ page }) => {
  const panel = await open(page, 'Bumper');
  const gap = { outline_id: crypto.randomUUID(), slug: 'gap', view: 'front', use: 'panel', closed: false, corners: [], provenance: 'Invented', points: [[0, 450], [600, 470], [800, 500]] };
  await command(page, 'define_outline', gap);
  await page.getByRole('button', { name: 'Refresh' }).click();
  await page.getByRole('button', { name: 'Front', exact: true }).click();
  await panel.getByRole('list').getByRole('button', { name: 'gap' }).click();
  await expect(panel).toContainText('The right half is its mirror image.');
  await expect(panel.getByRole('combobox', { name: 'Part' }).getByRole('option')).toHaveText(['Not given', 'Front bumper', 'Another part']);
  await panel.getByRole('button', { name: 'Edit line' }).click();
  await panel.getByRole('button', { name: 'Next point' }).click();
  await panel.getByLabel('Outline point Y in millimetres').fill('-30');
  await expect(panel.getByRole('status', { name: 'Outline state' })).toHaveText('Point 1 is on the right half. Trace the left half only.');
  await expect(panel.getByRole('button', { name: 'Save line' })).toBeDisabled();
});
