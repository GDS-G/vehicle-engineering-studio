import { readFileSync } from 'node:fs';
import path from 'node:path';
import { expect, QUEUE, test, type Page } from './test';
import { difference } from './pixels';

// These tests build real CAD parts, so they need `uv sync --locked --extra cad`.
// The 10 x 20 x 30 mm test box, 40 times as large. A tiny part would never fill the view.
const box = readFileSync(path.resolve(import.meta.dirname, '../../../fixtures/cad/box.json'), 'utf8').replace(
  /\b[123]0\.0\b/g,
  (size) => `${Number(size) * 40}.0`,
);
const BOX = { name: 'box.json', mimeType: 'application/json', buffer: Buffer.from(box) };
const notice = (page: Page) => page.getByTestId('notice');
const form = (page: Page) => page.getByRole('form', { name: 'New job' });

async function openJobs(page: Page, name: string) {
  await page.goto('/');
  await page.getByLabel('New project').fill(name);
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('revision')).toHaveText('Revision 0');
  await page.getByRole('tab', { name: 'Jobs' }).click();
  return page.url().split('/').pop()!;
}
const jobs = async (page: Page, id: string) => (await page.request.get(`/v1/projects/${id}/jobs`)).json();
/** Another client starts a job with the same API. */
const post = (page: Page, id: string, base: number, rest: string) =>
  page.request.post(`/v1/projects/${id}/jobs`, {
    headers: { 'content-type': 'application/json' },
    data: Buffer.from(
      `{"schema_version":"1.2","project_id":"${id}","base_revision":${base},"idempotency_key":"${crypto.randomUUID()}",${rest}}`,
    ),
  });

test('a recipe file becomes a part, which is then placed to be seen', async ({ page }) => {
  test.setTimeout(120_000);
  const id = await openJobs(page, 'Recipe');
  await page.getByRole('button', { name: 'New job' }).click();
  await expect(form(page).getByRole('combobox', { name: 'Job' })).toBeFocused();
  await expect(form(page).getByRole('button', { name: 'Start job' })).toBeDisabled();

  await form(page).getByLabel('Recipe file').setInputFiles({ name: 'x.json', mimeType: 'application/json', buffer: Buffer.from('{}') });
  await expect(form(page).getByRole('alert')).toContainText('x.json is not a VES CAD recipe.');
  await form(page).getByLabel('Recipe file').setInputFiles(BOX);
  await expect(form(page)).toContainText('synthetic-box, revision 1. Synthetic test, invented values.');
  await expect(form(page).getByRole('alert')).toHaveCount(0);

  // The form, and the file in it, survive a change of tab.
  await page.getByRole('tab', { name: 'Findings' }).click();
  await page.getByRole('tab', { name: 'Jobs' }).click();
  await form(page).getByRole('button', { name: 'Start job' }).click();
  await expect(notice(page)).toHaveText('Started Build CAD part on revision 0.');
  await expect(page.getByRole('button', { name: 'New job' })).toBeFocused();
  await expect(page.getByRole('row', { name: /^Build CAD part synthetic-box Succeeded .*Saved revision 1/ })).toBeVisible(QUEUE);
  await expect(page.getByTestId('revision')).toHaveText('Revision 1');

  // Every file of a job can be saved, also those that the window does not show.
  await page.getByText(/^Save files/).click();
  const saved = page.waitForEvent('download');
  await page.getByRole('button', { name: /^Save .+\.step$/ }).first().click();
  const file = await saved;
  expect(readFileSync(await file.path(), 'latin1')).toMatch(/^ISO-10303-21;/);
  await expect(notice(page)).toHaveText(`Downloaded ${file.suggestedFilename()}.`);

  // The same file from another client is the same recipe, so numbers were not rewritten on the way.
  const again = await post(page, id, 1, `"job_type":"cad-recipe","params":{"recipe":${box}}`);
  expect(again.status(), await again.text()).toBe(202);

  // The part is placed, but the first answer is lost. Pressing again finds out and adds no second copy.
  await page.route(
    '**/commands',
    async (route) => {
      await route.fetch();
      await route.abort();
    },
    { times: 1 },
  );
  await page.getByRole('button', { name: /^Place at origin/ }).first().click();
  await expect(notice(page)).toHaveText(
    'The VES API did not answer. synthetic-box may have been placed. Press Place at origin again to check.',
  );
  await page.getByRole('button', { name: /^Place at origin/ }).first().click();
  await expect(notice(page)).toHaveText(
    'Placed synthetic-box at the origin in revision 2. This is for viewing, not a fitted position.',
  );
  await expect(page.getByRole('treeitem', { name: /^synthetic-box/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Place at origin/ })).toHaveCount(0);
  await expect(page.getByText('1 instance', { exact: true })).toBeVisible();
  // Fit shows all of a single part, and makes good use of the view.
  await page.getByRole('button', { name: 'Fit', exact: true }).click();
  const canvas = page.locator('canvas');
  await page.mouse.move(0, 0);
  const shown = await canvas.screenshot();
  await page.getByRole('treeitem', { name: /^synthetic-box/ }).locator('.eye').click();
  await page.mouse.move(0, 0);
  const seen = await difference(page, shown, await canvas.screenshot());
  const size = (await canvas.boundingBox())!;
  expect(seen.x[0]).toBeGreaterThan(5);
  expect(seen.y[0]).toBeGreaterThan(5);
  expect(seen.x[1]).toBeLessThan(size.width - 5);
  expect(seen.y[1]).toBeLessThan(size.height - 5);

  const { assembly } = await (await page.request.get(`/v1/projects/${id}/snapshot`)).json();
  expect(assembly.instances).toHaveLength(1);
  expect(assembly.instances[0].transform).toEqual({ translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] });
});

test('placing a part that surrounds the view moves the view back to show it', async ({ page }) => {
  test.setTimeout(120_000);
  const id = await openJobs(page, 'Fit after placing');
  const rim = readFileSync(path.resolve(import.meta.dirname, '../../../fixtures/cad/rim.json'), 'utf8');
  const small = box.replace(/\b(400|800|1200)\.0\b/g, (size) => `${Number(size) / 40}.0`);
  for (const [base, recipe] of [small, rim].entries()) {
    const sent = await post(page, id, base, `"job_type":"cad-recipe","params":{"recipe":${recipe}}`);
    expect(sent.status(), await sent.text()).toBe(202);
    await expect(page.getByRole('row', { name: new RegExp(`Succeeded .*Saved revision ${base + 1}`) })).toBeVisible(QUEUE);
  }
  // The first part of a project is always fitted, so only the second placement shows anything.
  await page.getByRole('button', { name: /^Place at origin synthetic-box/ }).click();
  await expect(page.getByRole('treeitem', { name: /^synthetic-box/ })).toBeVisible();
  await page.getByRole('button', { name: /^Place at origin synthetic-rim/ }).click();
  await expect(notice(page)).toContainText('Placed synthetic-rim at the origin');

  const canvas = page.locator('canvas');
  const rimRow = page.getByRole('treeitem', { name: /^synthetic-rim/ });
  // The notice can appear a frame before the view moves, so measure again until it has.
  await expect(async () => {
    await page.mouse.move(0, 0);
    const shown = await canvas.screenshot();
    await rimRow.locator('.eye').click();
    await page.mouse.move(0, 0);
    const hidden = await canvas.screenshot();
    await rimRow.locator('.eye').click();
    const seen = await difference(page, shown, hidden);
    const size = (await canvas.boundingBox())!;
    expect(seen.x[0]).toBeGreaterThan(5);
    expect(seen.y[0]).toBeGreaterThan(5);
    expect(seen.x[1]).toBeLessThan(size.width - 5);
    expect(seen.y[1]).toBeLessThan(size.height - 5);
  }).toPass({ timeout: 10_000 });
});

test('a lost answer never starts a job twice', async ({ page }) => {
  const id = await openJobs(page, 'Lost answer');
  await page.getByRole('button', { name: 'New job' }).click();
  await form(page).getByLabel('Recipe file').setInputFiles(BOX);
  // The service gets the request, but its answer never arrives.
  await page.route(
    '**/jobs',
    async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      await route.fetch();
      await route.abort();
      await page.unroute('**/jobs');
    },
  );
  await form(page).getByRole('button', { name: 'Start job' }).click();
  await expect(form(page).getByRole('alert')).toContainText('The job may have started.');
  expect(await jobs(page, id)).toHaveLength(1);
  // Nothing can be changed while the outcome is unknown.
  await expect(form(page).getByRole('combobox', { name: 'Job' })).toBeDisabled();
  // Closing the form does not forget it either, so the same recipe cannot go out as a second job.
  await form(page).getByRole('button', { name: 'Close' }).click();
  await page.getByRole('button', { name: 'Check unanswered job' }).click();
  await expect(form(page).getByRole('alert')).toContainText('The job may have started.');
  await expect(form(page).getByRole('button', { name: 'Start job' })).toHaveCount(0);
  await form(page).getByRole('button', { name: 'Check again' }).click();
  await expect(notice(page)).toContainText('Started Build CAD part');
  expect(await jobs(page, id)).toHaveLength(1);
});

test('a refused job says why, and a changed project does not lose the form', async ({ page }) => {
  const id = await openJobs(page, 'Refused');
  await page.getByRole('button', { name: 'New job' }).click();
  const start = form(page).getByRole('button', { name: 'Start job' });
  const bad = box.replace('"box",\n      "profile"', '"BOX",\n      "profile"');
  expect(bad).not.toBe(box);
  await form(page).getByLabel('Recipe file').setInputFiles({ name: 'bad.json', mimeType: 'application/json', buffer: Buffer.from(bad) });
  await start.click();
  await expect(form(page).getByRole('alert')).toContainText(
    'The job was not started. recipe.steps.0.extrude.id: String should match',
  );
  await expect(form(page).getByRole('alert')).not.toContainText('may have started');

  await form(page).getByLabel('Recipe file').setInputFiles(BOX);
  await expect(form(page).getByLabel('Time limit in minutes')).toHaveValue('10');
  const answer = await page.request.post(`/v1/projects/${id}/commands`, {
    data: {
      ...{ schema_version: '1.1', project_id: id, base_revision: 0, idempotency_key: 'other' },
      ...{ operation: 'create_checkpoint', args: { label: 'Another client' } },
    },
  });
  expect(answer.ok(), await answer.text()).toBe(true);
  await start.click();
  await expect(form(page).getByRole('alert')).toContainText('the project has changed');
  expect(await jobs(page, id)).toHaveLength(0);
  await expect(form(page)).toContainText('Runs on revision 1, the latest.');
  await start.click();
  await expect(notice(page)).toHaveText('Started Build CAD part on revision 1.');
});

test('a job stopped by its time limit offers a longer one', async ({ page }) => {
  test.setTimeout(120_000);
  const id = await openJobs(page, 'Time limit');
  await page.getByRole('button', { name: 'New job' }).click();
  await form(page).getByLabel('Recipe file').setInputFiles(BOX);
  await form(page).getByLabel('Time limit in minutes').fill('0.02'); // One second, too short to load the CAD tools.
  await form(page).getByRole('button', { name: 'Start job' }).click();
  const stopped = page.getByRole('row', { name: /^Build CAD part synthetic-box Failed .*Stopped at its time limit of 1 second/ });
  await expect(stopped).toBeVisible(QUEUE);
  await stopped.getByRole('button', { name: 'Try with 1 min' }).click();

  // The same file is still there, so nothing has to be chosen again.
  await expect(form(page)).toContainText('synthetic-box, revision 1.');
  await expect(form(page).getByLabel('Time limit in minutes')).toHaveValue('1');
  await form(page).getByRole('button', { name: 'Start job' }).click();
  await expect(page.getByRole('row', { name: /^Build CAD part synthetic-box (Queued|Running|Succeeded)/ })).toBeVisible();
  const [retried, first] = await jobs(page, id);
  expect([first.timeout_s, retried.timeout_s]).toEqual([1, 60]);
  expect(retried.params).toEqual(first.params);
});

test('a running job can be cancelled', async ({ page }) => {
  const id = await openJobs(page, 'Cancel');
  expect((await post(page, id, 0, '"job_type":"mock","params":{"seconds":90}')).status()).toBe(202);
  await page.getByRole('row', { name: /^mock (Queued|Running)/ }).getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByRole('row', { name: /^mock Cancelled/ })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole('button', { name: 'Cancel' })).toHaveCount(0);
});

test('an export sends its settings, and a job that is not installed cannot start', async ({ page }) => {
  // This service has no Blender, so its answers about exports are stand-ins.
  let blender = false;
  await page.route('**/v1/capabilities', (route) =>
    route.fulfill({
      json: {
        job_types: [
          { name: 'mock', available: true },
          { name: 'cad-recipe', available: true },
          { name: 'blender-export', available: blender },
        ],
      },
    }),
  );
  const id = await openJobs(page, 'Export');
  await page.getByRole('button', { name: 'New job' }).click();
  const type = form(page).getByRole('combobox', { name: 'Job' });
  await expect(type.getByRole('option')).toHaveText(['Build CAD part', 'Export to GLB (not available)']);
  await type.selectOption('blender-export');
  await expect(form(page)).toContainText('It needs the CAD tools (build123d), Blender and the glTF Validator.');
  await expect(form(page).getByRole('button', { name: 'Start job' })).toBeDisabled();

  blender = true;
  await page.reload();
  await page.getByRole('tab', { name: 'Jobs' }).click();
  await page.getByRole('button', { name: 'New job' }).click();
  await type.selectOption('blender-export');
  const start = form(page).getByRole('button', { name: 'Start job' });
  await form(page).getByLabel('Angle tolerance in radians').fill('wide');
  await expect(start).toBeDisabled();
  await form(page).getByLabel('Angle tolerance in radians').fill('0.1');
  await form(page).getByLabel('Surface tolerance in millimetres').fill('0.25');
  await form(page).getByLabel('Time limit in minutes').fill('2.5');
  let sent;
  await page.route('**/jobs', (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    sent = route.request().postDataJSON();
    return route.fulfill({ status: 202, json: { base_revision: 0 } });
  });
  await start.click();
  await expect(notice(page)).toHaveText('Started Export to GLB on revision 0.');
  expect(sent).toEqual({
    ...{ schema_version: '1.2', project_id: id, base_revision: 0, idempotency_key: expect.any(String) },
    ...{ job_type: 'blender-export', timeout_s: 150, params: { tolerance: { chordal_mm: 0.25, angular_rad: 0.1 } } },
  });
});
