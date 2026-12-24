import { execFileSync } from 'node:child_process';
import { readdirSync, rmSync } from 'node:fs';
import path from 'node:path';
import { ownStudio } from './own';
import { expect, test, type Page } from './test';

// The settings hold for the whole studio, so these tests run in turn.
const { HOME, data } = ownStudio(4181);

/** An invented picture: a white sheet with one coloured bar. */
async function picture(page: Page, colour: string) {
  const url = await page.evaluate((fill) => {
    const canvas = document.createElement('canvas');
    [canvas.width, canvas.height] = [400, 200];
    const ink = canvas.getContext('2d')!;
    ink.fillStyle = '#fff';
    ink.fillRect(0, 0, 400, 200);
    ink.fillStyle = fill;
    ink.fillRect(100, 90, 200, 20);
    return canvas.toDataURL('image/png');
  }, colour);
  return { mimeType: 'image/png', buffer: Buffer.from(url.split(',')[1], 'base64') };
}
async function project(page: Page, name: string) {
  await page.goto(HOME);
  await page.getByLabel('New project').fill(name);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('button', { name: 'Drawing', exact: true })).toBeVisible();
}
const panelOf = (page: Page) => page.getByRole('complementary', { name: 'Drawing' });
async function leftView(page: Page) {
  await page.getByRole('button', { name: 'Left', exact: true }).click();
  await page.getByRole('button', { name: 'Drawing', exact: true }).click();
  return panelOf(page);
}
const files = () => readdirSync(path.join(data(), 'drawings'), { recursive: true, withFileTypes: true }).filter((e) => e.isFile());
const KEPT = 'Kept with the project, with its scale and position.';

test('a loaded drawing is there again with its scale and position', async ({ page }) => {
  await project(page, 'Kept at once');
  const panel = await leftView(page);
  await panel.locator('input[type=file]').setInputFiles({ name: 'side #1 & más.png', ...(await picture(page, '#d000d0')) });
  await expect(panel).toContainText(KEPT);
  const type = (name: string, value: string) => panel.getByLabel(name).fill(value);
  await type('Point A X in pixels', '100');
  await type('Point A Y in pixels', '100');
  await type('Point B X in pixels', '300');
  await type('Point B Y in pixels', '100');
  await type('Distance from A to B in millimetres', '2500');
  await panel.getByRole('button', { name: 'Set scale' }).click();
  // Leaving at once must not lose the last move.
  await type('Point A X in millimetres', '1250');
  await page.goto(`${HOME}/#/`);
  await page.getByRole('button', { name: 'Kept at once' }).click();
  await leftView(page);
  await expect(panel.getByText('side #1 & más.png')).toBeVisible();
  await expect(panel).toContainText(KEPT);
  await expect(panel.getByRole('status', { name: 'Drawing accuracy' })).toHaveText('1 px is 12.5 mm.');
  expect(files()).toHaveLength(1);
  const id = page.url().split('/').pop();
  const { views, ai_may_see } = await (await page.request.get(`${HOME}/v1/projects/${id}/drawings`)).json();
  expect(views[0]).toMatchObject({ view: 'left', mm_per_pixel: 12.5, quarter_turns: 0, size_px: [400, 200] });
  // The middle of the picture is 100 pixels behind A, which lies at X 1250. X runs to the left here.
  expect(views[0].position_mm[0]).toBeCloseTo(0, 6);
  expect(ai_may_see).toBe(false);
});

test('two windows do not overwrite each other', async ({ page, context }) => {
  await project(page, 'Two windows');
  const panel = await leftView(page);
  await panel.locator('input[type=file]').setInputFiles({ name: 'first.png', ...(await picture(page, '#d00000')) });
  await expect(panel).toContainText(KEPT);
  const other = await context.newPage();
  await other.goto(page.url());
  const there = await leftView(other);
  await expect(there.getByText('first.png')).toBeVisible();
  await there.locator('input[type=file]').setInputFiles({ name: 'second.png', ...(await picture(other, '#0000d0')) });
  await expect(there).toContainText(KEPT);

  await panel.getByRole('button', { name: 'Turn 90° left' }).click();
  await expect(panel.getByRole('alert')).toContainText('Another window changed the drawing of this view');
  await expect(panel.getByText('first.png').first()).toBeVisible();
  await panel.getByRole('button', { name: 'Use the saved one' }).click();
  await expect(panel.locator('.file')).toHaveText('second.png');
  await expect(panel).toContainText(KEPT);

  // The first one is still in the project, and comes back or goes.
  const rest = panel.getByRole('region', { name: 'Kept drawings' });
  await rest.getByRole('button', { name: 'Use here first.png' }).click();
  await expect(panel.locator('.file')).toHaveText('first.png');
  await expect(rest.getByRole('listitem')).toHaveText(/second\.png/);
  await rest.getByRole('button', { name: 'Delete second.png' }).click();
  await rest.getByRole('button', { name: 'Delete it' }).click();
  await expect(rest.getByRole('listitem')).toHaveCount(0);

  // Removing takes the drawing out of the view only.
  await panel.getByRole('button', { name: 'Remove', exact: true }).click();
  await expect(rest.getByRole('listitem')).toHaveText(/first\.png/);
  await page.reload();
  await leftView(page);
  await expect(rest.getByRole('listitem')).toHaveText(/first\.png/);
  await expect(panel.locator('.file')).toHaveCount(0);
});

test('a lost answer and a full disk do not lose or double anything', async ({ page }) => {
  await project(page, 'Trouble');
  const panel = await leftView(page);
  await page.route('**/drawings/sha256:*', (route) =>
    route.fulfill({ status: 503, json: { error: { code: 'no_space', message: 'The disk is full' } } }),
  );
  await panel.locator('input[type=file]').setInputFiles({ name: 'plan.png', ...(await picture(page, '#a06000')) });
  await expect(panel.getByRole('alert')).toContainText('The drawing was not kept. The disk is full.');
  await page.unroute('**/drawings/sha256:*');
  await panel.getByRole('button', { name: 'Try again' }).click();
  await expect(panel).toContainText(KEPT);

  // The service saves the turn, but its answer gets lost.
  let lost = 0;
  await page.route('**/drawing-views/left', async (route) => {
    await route.fetch();
    lost++;
    await route.abort();
  });
  await panel.getByRole('button', { name: 'Turn 90° left' }).click();
  await expect.poll(() => lost).toBe(1);
  await page.unroute('**/drawing-views/left');
  await expect(panel).toContainText(KEPT);
  await panel.getByRole('button', { name: 'Turn 90° left' }).click();
  const id = page.url().split('/').pop();
  const saved = async () => (await (await page.request.get(`${HOME}/v1/projects/${id}/drawings`)).json()).views[0];
  await expect.poll(async () => (await saved()).quarter_turns).toBe(2);
  expect((await saved()).version).toBe(3);
  await expect(panel.getByRole('alert')).toHaveCount(0);
});

test('the person decides whether an AI may see the drawings', async ({ page }) => {
  await project(page, 'Shared');
  const panel = await leftView(page);
  await panel.locator('input[type=file]').setInputFiles({ name: 'shared.png', ...(await picture(page, '#00a000')) });
  const choice = panel.getByRole('checkbox', { name: 'AI may see the drawings of this project' });
  await expect(choice).not.toBeChecked();
  await expect(panel).toContainText('A picture that an AI reads goes to the company that runs that AI.');
  await choice.click();
  await expect(choice).toBeChecked();
  await page.reload();
  await leftView(page);
  await expect(choice).toBeChecked();

  // What an AI then looks at is listed on the start page.
  const repo = path.resolve(import.meta.dirname, '../../..');
  const python = process.env.VES_PYTHON ?? path.join(repo, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
  const look = `
import sys, uuid
from pathlib import Path
from ves.drawings import DrawingService
from ves.service import ProjectService
service, project = DrawingService(ProjectService(Path(sys.argv[1]))), uuid.UUID(sys.argv[2])
service.show(project, service.list(project).drawings[0].sha256)
`;
  execFileSync(python, ['-c', look, data(), page.url().split('/').pop()!], { cwd: repo });
  await page.goto(HOME);
  await page.getByText('Settings and disk space').click();
  const list = page.getByRole('region', { name: 'What an AI looked at, and what was deleted' });
  await expect(list.getByRole('listitem').first()).toContainText('An AI looked at a drawing: shared.png');
  await expect(list.getByRole('listitem').first()).toContainText('Shared, ');
});

test('on request, a drawing stays in the window until the person keeps it', async ({ page }) => {
  await page.goto(HOME);
  await page.getByText('Settings and disk space').click();
  const settings = page.locator('.settings');
  await expect(settings.getByRole('radio', { name: 'As soon as I load it' })).toBeChecked();
  await settings.getByRole('radio', { name: /Only when I press/ }).click();
  await expect(settings.getByRole('radio', { name: /Only when I press/ })).toBeChecked();
  await expect(settings.getByRole('region', { name: 'Disk space' })).toContainText(/Drawings.*4 drawings/);

  await project(page, 'On request');
  const panel = await leftView(page);
  const wrote: string[] = [];
  page.on('request', (r) => r.method() !== 'GET' && wrote.push(`${r.method()} ${r.url()}`));
  const before = files().length;
  await panel.locator('input[type=file]').setInputFiles({ name: 'mine.png', ...(await picture(page, '#008080')) });
  await expect(panel).toContainText('Only in this window.');
  await panel.getByRole('button', { name: 'Turn 90° left' }).click();
  await page.waitForTimeout(1500); // Longer than a moved drawing needs to be saved.
  expect(wrote).toEqual([]);
  expect(files()).toHaveLength(before);
  await panel.getByRole('button', { name: 'Keep with project' }).click();
  await expect(panel).toContainText(KEPT);
  expect(files()).toHaveLength(before + 1);
});

test('a drawing whose file is gone is named, and can be loaded again', async ({ page }) => {
  await page.goto(HOME);
  await page.getByRole('button', { name: 'On request' }).click();
  const id = page.url().split('/').pop()!;
  rmSync(path.join(data(), 'drawings', id), { recursive: true });
  await page.reload();
  const panel = await leftView(page);
  await expect(panel.getByRole('alert')).toContainText('The kept file of mine.png is gone or damaged. Load the drawing again.');
});
