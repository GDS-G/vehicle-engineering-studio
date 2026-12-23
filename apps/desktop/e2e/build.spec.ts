import { expect, test, type Page } from './test';
import { glb } from './glb';

// The service cannot build vehicles yet, so these tests answer in its place, as agreed with VES-0036.
const identity = { translation_mm: [0, 0, 0] as [number, number, number], rotation_xyzw: [0, 0, 0, 1] as [number, number, number, number] };
const box = (name: string, low: number[], high: number[]) => ({ instance_id: name, parent_id: null, transform: identity, name, low, high });
const file = glb([box('body', [-2000, -800, 300], [2200, 800, 1400]), box('frame', [-1900, -500, 200], [2000, 500, 300])]);
const REPORT = {
  result: 'fail',
  parts: [
    {
      ...{ name: 'body', title: 'Body', built: true, files: { step: 'body.step' }, result: 'fail', message: null, depth_source: 'assumed' },
      checks: [
        { check: 'body-length', sentence: 'Length of the body', result: 'fail', measured: 4200, expected: 4210, tolerance: 3, unit: 'mm' },
        { check: 'body-width', sentence: 'Width of the body', result: 'pass', measured: 1600, expected: 1600, tolerance: 3, unit: 'mm' },
        { check: 'body-roof', sentence: 'Roof height', result: 'something new' },
      ],
    },
    { name: 'frame', title: 'Frame', built: true, files: { step: 'frame.step' }, result: 'pass', checks: [], depth_source: null },
    { name: 'floor', title: 'Floor', built: true, files: {}, result: 'pass', checks: [], depth_source: null },
    { name: 'glass', title: 'Glass', built: false, files: {}, result: 'fail', message: 'The windows are missing.', checks: [] },
  ],
  checks: [{ sentence: 'Frame and body do not overlap', result: 'pass', measured: 0, at_least: null }],
  left_out: [{ code: 'x', field: 'outline:plan', part: 'body', sentence: 'No plan outline.' }],
  views: [{ view: 'side', average_mm: 1.1, largest_mm: 4, overlap: null, places: 120, not_measured: 14, depth_picture: null }],
  files: { assembly: 'assembly.step', glb: 'vehicle.glb', report: 'report.json' },
};
const names = ['body.step', 'report.json', 'frame.step', 'vehicle.glb', 'assembly.step'];

type Fake = { available?: boolean; missing?: string | null; check?: object; checks?: string };
async function fake(page: Page, { available = true, missing = null, check = {}, checks = 'fail' }: Fake = {}) {
  const jobs: Record<string, unknown>[] = [];
  const bodies: string[] = [];
  const seen: string[] = [];
  let lose = false;
  await page.route('**/v1/capabilities', (r) => r.fulfill({ json: { job_types: [{ name: 'vehicle-build', available, missing }] } }));
  await page.route('**/vehicle-check?revision=*', (r) => {
    seen.push(new URL(r.request().url()).search);
    return r.fulfill({ json: { buildable: true, missing: [], assumptions: [], conflicts: [], left_out: [], ...check } });
  });
  await page.route('**/jobs', async (r) => {
    if (r.request().method() === 'GET') return r.fulfill({ json: jobs });
    const body = JSON.parse(r.request().postData()!);
    bodies.push(r.request().postData()!);
    if (!jobs.some((j) => j.idempotency_key === body.idempotency_key)) {
      jobs.unshift({
        ...{ job_id: crypto.randomUUID(), project_id: body.project_id, job_type: body.job_type, node_id: null, base_revision: body.base_revision },
        ...{ idempotency_key: body.idempotency_key, params: {}, status: 'running', cancel_requested: false, attempts: 1, max_attempts: 1 },
        ...{ timeout_s: 900, created_at: '2026-01-01T00:00:00+00:00', error: null, report: null, artifacts: [], new_revision: null, replayed: false },
      });
    }
    return lose ? r.abort() : r.fulfill({ status: 202, json: jobs[0] });
  });
  await page.route('**/artifacts/*', (r) =>
    r.fulfill({ body: r.request().url().endsWith('.glb') ? Buffer.from(file) : 'STEP', contentType: 'application/octet-stream' }),
  );
  return {
    ...{ bodies, seen },
    lose: (on: boolean) => (lose = on),
    finish: (change: object = {}) =>
      Object.assign(jobs[0], {
        ...{ status: 'succeeded', checks, report: REPORT },
        ...{ artifacts: names.map((name) => ({ name, artifact_id: 'a', size_bytes: 1 })), ...change },
      }),
  };
}
async function open(page: Page, name: string) {
  await page.goto('/');
  await page.getByLabel('New project').fill(name);
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('revision')).toHaveText('Revision 0');
  await page.getByRole('tab', { name: 'Build' }).click();
  return page.getByRole('tabpanel');
}
const banner = (page: Page) => page.getByRole('status', { name: 'Build in the view' });

test('a build with a failed check is shown part by part, and never as passed', async ({ page }) => {
  const service = await fake(page);
  const panel = await open(page, 'Build');
  await expect(panel).toContainText('Nothing missing was found. Some problems show only in a build.');
  await panel.getByRole('button', { name: 'Build revision 0' }).click();
  await expect(panel).toContainText('Building');
  await expect(panel.getByRole('button', { name: 'Build revision 0' })).toBeDisabled();
  expect(JSON.parse(service.bodies[0])).toMatchObject({ job_type: 'vehicle-build', base_revision: 0, params: {} });
  expect(JSON.parse(service.bodies[0])).not.toHaveProperty('timeout_s');

  service.finish({ status: 'running', progress: { done: 1, total: 4, step: 'Building the body' }, checks: undefined, report: null, artifacts: [] });
  await expect(panel).toContainText('Building the body, 1 of 4 steps done');
  service.finish();
  await expect(panel).toContainText('Built, 1 check failed, 1 part was not built.');
  await expect(panel).toContainText('PRELIMINARY TEST');
  await expect(panel).not.toContainText('its checks passed');
  const parts = panel.getByRole('table', { name: 'Built parts' });
  const row = (name: string) => parts.getByRole('row', { name: new RegExp(`^${name}`) });
  await expect(row('Body')).toContainText('Failed: Length of the body (4200, expected 4210 ± 3 mm)');
  await expect(row('Body')).toContainText('Not measured: Roof height'); // An unknown result is not a passed check.
  await expect(row('Body')).toContainText('1 passed');
  await expect(row('Glass')).toContainText('Not builtThe windows are missing.');
  await expect(row('Frame')).toContainText('Not known');
  const side = panel.getByRole('table', { name: 'Difference from the drawings' }).getByRole('row', { name: /^Side/ });
  await expect(side).toHaveText('Side1.1 mm4 mmNot measured120, 14 not measured');
  await expect(panel.getByRole('list', { name: 'Files' }).getByRole('listitem')).toHaveText([
    ...['Save CAD file, all parts (STEP)', 'Save 3D model (GLB)', 'Save Body (STEP)', 'Save Frame (STEP)', 'Save Full report'],
  ]);

  const saved = page.waitForEvent('download');
  await panel.getByRole('button', { name: 'Save CAD file, all parts (STEP)' }).click();
  expect((await saved).suggestedFilename()).toBe('assembly.step');
  await expect(page.getByTestId('notice')).toHaveText('Downloaded assembly.step.');

  // The built parts stand in the tree and the view, in the place where the project has them.
  await panel.getByRole('button', { name: 'Show in view' }).click();
  await expect(banner(page)).toContainText('PRELIMINARY TESTBuild of revision 0.Built, 1 check failed, 1 part was not built.Not in the 3D model: Floor.');
  await expect(page.getByRole('treeitem')).toHaveCount(2);
  await page.getByRole('button', { name: 'Measure' }).click();
  await page.getByRole('button', { name: 'Left', exact: true }).click();
  const canvas = page.locator('canvas');
  const { width, height } = (await canvas.boundingBox())!;
  await page.waitForTimeout(300);
  // Both picks are on the side of the body, 800 mm left of the middle.
  await canvas.click({ position: { x: width / 2 - 40, y: height / 2 } });
  await canvas.click({ position: { x: width / 2 + 40, y: height / 2 } });
  await expect(page.getByRole('status', { name: 'Measurement' })).toContainText('Body to Body');
  await expect(page.getByRole('status', { name: 'Measurement' })).toContainText(/X, Y, Z: −?[\d.]+, 0, 0 mm/);
  await page.getByRole('button', { name: 'Measure' }).click();
  await row('Frame').getByRole('button', { name: 'Frame', exact: true }).click();
  await expect(page.getByRole('treeitem', { name: /^Frame/ })).toHaveAttribute('aria-selected', 'true');
  await banner(page).getByRole('button', { name: 'Show project' }).click();
  await expect(page.getByRole('treeitem')).toHaveCount(0);
  await expect(banner(page)).toHaveCount(0);
});

test('what is missing leads to its input, and unsaved sizes are named', async ({ page }) => {
  const item = (field: string | null, sentence: string) => ({ code: 'c', field, part: null, sentence });
  const service = await fake(page, {
    check: { buildable: false, missing: [item('wheelbase_mm', 'The wheelbase is unknown.'), item('outline:plan', 'There is no plan outline.'), item(null, 'Something else.')] },
  });
  const panel = await open(page, 'Missing');
  await expect(panel).toContainText('Revision 0 cannot be built yet.');
  await expect(panel.getByRole('button', { name: 'Build revision 0' })).toBeDisabled();
  await expect(panel.getByRole('button', { name: /^Go to input/ })).toHaveCount(2);
  await panel.getByRole('button', { name: 'Go to input for: There is no plan outline.' }).click();
  await expect(page.getByRole('button', { name: 'Top', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('button', { name: 'Load drawing' })).toBeVisible();
  await panel.getByRole('button', { name: 'Go to input for: The wheelbase is unknown.' }).click();
  const wheelbase = page.getByLabel('Wheelbase in millimetres');
  await expect(wheelbase).toBeFocused();
  await wheelbase.fill('2600');
  await expect(panel).toContainText('Outlines or sizes are not saved. A build uses only what is saved.');
  await page.getByRole('textbox', { name: 'Name' }).fill('Invented');
  await page.getByRole('textbox', { name: 'Where the sizes come from' }).fill('Test');
  await page.getByRole('button', { name: 'Save sizes' }).click();
  await expect(panel).toContainText('Revision 1 cannot be built yet.');
  expect(service.seen).toEqual(['?revision=0&plan=false', '?revision=1&plan=false']);
});

test('a start without an answer is sent again unchanged, and failures have no result', async ({ page }) => {
  const service = await fake(page);
  const panel = await open(page, 'Lost');
  service.lose(true);
  await panel.getByRole('button', { name: 'Build revision 0' }).click();
  await expect(panel.getByRole('alert')).toContainText('The build may or may not have started.');
  service.lose(false);
  await panel.getByRole('button', { name: 'Check again' }).click();
  await expect(page.getByTestId('notice')).toHaveText('Started a build of revision 0.');
  expect(service.bodies[1]).toBe(service.bodies[0]);
  service.finish({ status: 'failed', checks: undefined, report: null, artifacts: [], error: { code: 'timeout', message: 'It took too long' } });
  await expect(panel).toContainText('Failed. It took too long. There is no result.');
  await expect(panel.getByRole('button', { name: 'Show in view' })).toHaveCount(0);
  // A report without a verdict is not a good one.
  service.finish({ checks: undefined, error: null, report: { files: {} } });
  await expect(panel).toContainText('Built. The service does not say whether its checks passed.');
});

test('a computer that cannot build says why before anybody presses', async ({ page }) => {
  const service = await fake(page, { available: false, missing: 'The CAD tools are not installed.' });
  const panel = await open(page, 'Unavailable');
  await expect(panel).toContainText('This computer cannot build vehicles. The CAD tools are not installed.');
  await expect(panel.getByRole('button', { name: 'Build revision 0' })).toBeDisabled();
  expect(service.seen).toEqual([]); // The quick check would only say the same.
});

test('the service of today says that it cannot build yet', async ({ page }) => {
  const panel = await open(page, 'Today');
  await expect(panel).toContainText('This version of the service cannot build vehicles yet.');
  await expect(panel.getByRole('button', { name: 'Build revision 0' })).toBeDisabled();
});
