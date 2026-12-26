import { createHash } from 'node:crypto';
import { expect, test, type Page } from './test';
import { glb } from './glb';
import { pixels } from './sheet';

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
  await expect(panel).toContainText('The plan is complete. The body itself is checked during the build.');
  await panel.getByRole('button', { name: 'Build revision 0' }).click();
  await expect(panel).toContainText('Building');
  await expect(panel.getByRole('button', { name: 'Build revision 0' })).toBeDisabled();
  expect(JSON.parse(service.bodies[0])).toMatchObject({ job_type: 'vehicle-build', base_revision: 0, params: {} });
  expect(JSON.parse(service.bodies[0])).not.toHaveProperty('timeout_s');

  service.finish({ status: 'running', progress: { done: 1, total: 4, step: 'Building the body' }, checks: undefined, report: null, artifacts: [] });
  await expect(panel).toContainText('Building the body, 1 of 4 steps done');
  service.finish();
  await expect(panel).toContainText('Not complete: Glass is missing. In the rest, 1 check failed.');
  await expect(panel.getByRole('region', { name: 'Missing parts' }).getByRole('listitem')).toHaveText(['Glass: The windows are missing.']);
  await expect(panel.getByRole('region', { name: 'Missing parts' })).toContainText('Finished: Body, Frame, Floor.');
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
  await expect(banner(page)).toContainText('PRELIMINARY TESTBuild of revision 0.Not complete: Glass is missing. In the rest, 1 check failed.Not in the 3D model: Floor.');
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

test('a finished vehicle appears by itself in an empty view, once', async ({ page }) => {
  await page.setViewportSize({ width: 1040, height: 740 });
  const conflicts = Array.from({ length: 30 }, (_, i) => ({ sentence: `Two inputs differ, number ${i}`, field: 'length_mm' }));
  const service = await fake(page, { checks: 'pass', check: { conflicts } });
  await page.route('**/v1/projects?limit=*', (route) => route.fulfill({ json: [] }));
  await page.goto('/');
  await page.getByRole('button', { name: 'Open a sample car' }).click();
  const start = page.locator('.start');
  await start.getByRole('button', { name: 'Go to Build' }).click();
  await page.getByRole('button', { name: 'Build revision 8' }).click();
  await expect(start.getByRole('heading')).toHaveText('The vehicle is being built');
  // The long list scrolls in its panel, and never makes the page itself longer.
  expect(await page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight)).toBeLessThanOrEqual(0);
  const whole = REPORT.parts.slice(0, 2).map((part) => ({ ...part, result: 'pass', checks: [REPORT.checks[0]] }));
  service.finish({ report: { ...REPORT, result: 'pass', left_out: [], parts: whole } });
  // It appears without a press, because the view was empty.
  await expect(banner(page)).toContainText('Build of revision 8.');
  await expect(banner(page)).toContainText('Built, and its checks passed.');
  await expect(start).toHaveCount(0);
  await expect(page.getByRole('region', { name: 'Build result' }).getByText('Built, and its checks passed.')).toBeInViewport();

  await banner(page).getByRole('button', { name: 'Show project' }).click();
  await expect(start.getByRole('heading')).toHaveText('The vehicle is built');
  await expect(start).toContainText('Revision 8, PRELIMINARY TEST. Built, and its checks passed.');
  await page.waitForTimeout(2500); // The list of jobs is read again. The project stays in the view.
  await expect(banner(page)).toHaveCount(0);
  await start.getByRole('button', { name: 'Show the vehicle' }).click();
  await expect(banner(page)).toBeVisible();
});

test('the end of a build is told while the view shows something else', async ({ page }) => {
  const service = await fake(page);
  await page.route('**/v1/projects?limit=*', (route) => route.fulfill({ json: [] }));
  await page.goto('/');
  await page.getByRole('button', { name: 'Open a sample car' }).click();
  await page.getByRole('tab', { name: 'Build' }).click();
  await page.getByRole('button', { name: 'Build revision 8' }).click();
  await expect(page.locator('.start').getByRole('heading')).toHaveText('The vehicle is being built');
  await page.getByRole('tab', { name: 'Findings' }).click();
  await page.getByRole('button', { name: 'Left', exact: true }).click();
  await page.getByRole('button', { name: 'Drawing', exact: true }).click();
  await expect(page.locator('.start')).toHaveCount(0); // The traced line of the sample is in the view.
  service.finish();
  await expect(page.getByTestId('notice')).toContainText('The build of revision 8 is finished. The Build tab shows it.');
  await expect(banner(page)).toHaveCount(0); // It does not push the drawing away.
});

test('an empty view says how a build ended when there is nothing to show', async ({ page }) => {
  const service = await fake(page);
  await page.route('**/v1/projects?limit=*', (route) => route.fulfill({ json: [] }));
  await page.goto('/');
  await page.getByRole('button', { name: 'Open a sample car' }).click();
  const start = page.locator('.start');
  const run = async () => {
    await page.getByRole('tab', { name: 'Build' }).click();
    await page.getByRole('button', { name: 'Build revision 8' }).click();
    await expect(start.getByRole('heading')).toHaveText('The vehicle is being built');
    await page.getByRole('tab', { name: 'Findings' }).click(); // Another tab must not hide the end.
  };
  const notice = page.getByTestId('notice');
  await run();
  service.finish({ status: 'failed', checks: undefined, report: null, artifacts: [], error: { code: 'worker', message: 'The worker stopped.' } });
  await expect(start.getByRole('heading')).toHaveText('The build failed');
  await expect(start).toContainText('The worker stopped. There is no result.');
  await expect(notice).toHaveText('The build of revision 8 failed.');

  await run();
  service.finish({ status: 'cancelled', checks: undefined, report: null, artifacts: [] });
  await expect(start.getByRole('heading')).toHaveText('Next: build the vehicle');
  await expect(notice).toHaveText('The build of revision 8 was cancelled.');

  await run();
  service.finish({ artifacts: [{ name: 'report.json', artifact_id: 'a', size_bytes: 1 }] });
  await expect(start.getByRole('heading')).toHaveText('The build is not complete');
  await expect(start).toContainText('This build has no 3D model to show.');
  await expect(start.getByRole('button', { name: 'Show the vehicle' })).toHaveCount(0);
  await expect(notice).toHaveText('The build of revision 8 is finished.');
  await start.getByRole('button', { name: 'Go to Build' }).click();
  await expect(page.getByRole('region', { name: 'Build result' })).toContainText('1 check failed');
});

test('a report in the form of the generator is read part by part', async ({ page }) => {
  await page.route('**/v1/build-rules', async (route) => {
    const answer = await route.fetch();
    const list = await answer.json();
    const own = (rule_id: string, text: string, check: unknown) =>
      ({ rule: { ...list.rules[0].rule, rule_id, version: 1, text, check }, local: true, recorded_at: null, projects: null });
    const seam = list.rules.find((each: { rule: { rule_id: string } }) => each.rule.rule_id === 'S1').rule.check;
    const added = [own('L2', 'Gaps are max. 40 mm (not at the hood).', seam), own('L3', 'Mirrors are round.', null), own('L4', 'Seams are even.', seam)];
    await route.fulfill({ response: answer, json: { ...list, rules: [...list.rules, ...added] } });
  });
  const service = await fake(page, { checks: 'incomplete' });
  const panel = await open(page, 'Counted');
  await panel.getByRole('button', { name: 'Build revision 0' }).click();
  const tunnel = 'The tunnel width is not known, so the tunnel is left out';
  const part = { built: true, files: {}, depth_source: null };
  service.finish({
    report: {
      result: 'incomplete',
      parts: [
        { ...part, name: 'frame', title: 'Frame', result: 'incomplete', message: `${tunnel}.`, checks: 1 },
        { ...part, name: 'body', title: 'Body', result: 'pass', message: null, checks: 416 },
      ],
      checks: [
        { sentence: tunnel, part: 'frame', result: 'not_measured' },
        { sentence: 'Length is 4200 mm', part: 'body', result: 'pass' },
        { sentence: 'Nothing overlaps', part: null, result: 'pass' },
      ],
      left_out: [{ sentence: tunnel, part: 'frame', field: null }],
      assumptions: [{ sentence: 'Roof width 1300 mm', part: 'frame' }, { sentence: 'Roof width 1300 mm', part: 'body' }],
      shortened: { assumptions: 12, checks: 418 },
      rules_used: [{ rule_id: 'S1', version: 1 }, { rule_id: 'L1', version: 2 }],
      rules_not_followed: [{ rule_id: 'B8', version: 1, reason: 'It makes no ribs yet' }, { rule_id: 'B9', version: 1 }, { rule_id: 'B12', version: 1, reason: 'It makes no ribs yet' },
        { rule_id: 'L2', version: 1, reason: 'A gap of 40 mm cannot be built' },
        ...['L3', 'L4', 'L5'].map((rule_id) => ({ rule_id, version: 1, reason: 'It does not read this rule. Only a check of the finished vehicle can tell' })), { rule_id: 'S6', version: 1, reason: 'It does not read this rule. Only a check of the finished vehicle can tell' }, { rule_id: 'S5', version: 99, reason: 'It does not read this rule. Only a check of the finished vehicle can tell' }],
      rules_unreadable: ['L7'],
      rules_not_listed: 2,
    },
  });
  const rows = panel.getByRole('table', { name: 'Built parts' }).getByRole('row');
  await expect(rows.nth(1)).toHaveText(`FrameNot completeNot measured: ${tunnel}Not known`);
  await expect(rows.nth(2)).toHaveText(/^BodyChecks passed1 passed.*415 more checks in the full report/);
  await expect(panel.getByRole('region', { name: 'Checks of the whole vehicle' })).toContainText(/1 passed.*3 more checks in the full report/);
  const assumed = panel.getByRole('region', { name: 'Assumed' });
  await expect(assumed.getByRole('listitem')).toHaveText(['frame, body: Roof width 1300 mm']);
  await expect(assumed).toContainText('12 more in the full report, which is among the files.');
  await expect(panel).toContainText('These rules shaped the build. Whether the finished car meets them, only a check can tell.');
  await expect(panel.getByRole('list', { name: 'Rules that shaped this build' }).getByRole('listitem')).toHaveText([/^Seams are 3 mm, .*\(S1\)$/, 'Rule L1, which is no longer in the list']);
  // An own rule without effect is said openly, whatever the reason, and its text is not cut.
  await expect(panel.getByRole('list', { name: 'Your rules that did not shape this build' }).getByRole('listitem')).toHaveText([
    'Gaps are max. 40 mm (not at the hood) (L2): A gap of 40 mm cannot be built.',
    'Mirrors are round (L3): Nothing measures this rule. A person has to look.',
    'Seams are even (L4): The build does not read this rule. Only a check can look at it.',
    'Rule L5, which is no longer in the list: The build does not read this rule.',
  ]);
  // The numbers stand behind names, in lists that are closed at first.
  const later = panel.getByRole('list', { name: 'Rules for the finished car' });
  await expect(later).toBeHidden();
  await panel.getByText('2 rules are for the finished car. Only a check can look at them.').click();
  await expect(later.getByRole('listitem')).toHaveText(['Every part is one valid, closed solid (S6)', 'Rule S5, version 99, which has changed since']);
  await panel.getByText('3 rules did not shape this build for another reason').click();
  await expect(panel.getByRole('list', { name: 'Rules with another reason' }).getByRole('listitem')).toHaveText([/\(B8\): It makes no ribs yet\.$/, 'Rule B9, version 1, which has changed since: The build gives no reason.', /\(B12\): It makes no ribs yet\.$/]);
  await expect(panel).toContainText('1 build rule was damaged, so this build did not get it.');
  await expect(panel).toContainText('What this build says about 2 more rules cannot be shown.');
});

test('a build without the list of rules says so, and still names your own rules', async ({ page }) => {
  let answers = false;
  await page.route('**/v1/build-rules', (r) => (answers ? r.fallback() : r.fulfill({ status: 500, json: { error: { code: 'internal', message: 'It broke' } } })));
  const service = await fake(page);
  const panel = await open(page, 'No list');
  await panel.getByRole('button', { name: 'Build revision 0' }).click();
  const reason = 'It does not read this rule. Only a check of the finished vehicle can tell';
  service.finish({ report: { ...REPORT, rules_used: [], rules_not_followed: [{ rule_id: 'L1', version: 1, reason }, { rule_id: 'S6', version: 1, reason }] } });
  await expect(panel).toContainText('No rule shaped this build.');
  await expect(panel).toContainText('The list of rules could not be read, so only their numbers are shown. It broke');
  const own = panel.getByRole('list', { name: 'Your rules that did not shape this build' }).getByRole('listitem');
  await expect(own).toHaveText(['Rule L1: The build does not read this rule.']);
  answers = true;
  await panel.getByRole('button', { name: 'Read the rules again' }).click();
  await expect(own).toHaveText(['Rule L1, which is no longer in the list: The build does not read this rule.']);
  await expect(panel).not.toContainText('The list of rules could not be read');
});

const near = (canvas: ReturnType<Page['locator']>, x: number, y: number) =>
  canvas.evaluate((c: HTMLCanvasElement, [px, py]) => [...c.getContext('2d')!.getImageData(px * c.width, py * c.height, 1, 1).data.slice(0, 3)], [x, y]);

test('what an AI noted stands apart, and only a person closes it', async ({ page }) => {
  const service = await fake(page);
  const note = (id: string, title: string) => ({
    ...{ job_id: 'j', by: 'ai', added_at: '2026-01-01T00:00:00+00:00', version: 1, state: 'open', closed_at: null, reason: null },
    concern: { id, code: 'from_ai_client', kind: 'design', title, part: 'body', unclear: 'It looks thin.', box_mm: [2000, -800, 200, 2400, 800, 400], view: 'side' },
  });
  const added = [note('a1', 'Thin pillar'), note('a2', 'Sharp corner')];
  const closed: Record<string, unknown>[] = [];
  let answers = false;
  await page.route('**/concerns', (r) => !answers ? r.fulfill({ status: 500, json: { error: { code: 'internal', message: 'It broke' } } }) : r.fulfill({ json: { job_id: 'j', status: 'succeeded', revision: 0, concerns: [], not_listed: 0, added, added_unreadable: 1 } }));
  await page.route('**/added-concerns/*/close', (r) => {
    const body = JSON.parse(r.request().postData()!);
    closed.push(body);
    if (closed.length === 1) return r.abort(); // The first answer gets lost.
    Object.assign(added.find((a) => r.request().url().includes(a.concern.id))!, { state: 'closed', version: 2, closed_at: '2026-01-02T00:00:00+00:00', reason: body.reason });
    return r.fulfill({ json: added[0] });
  });
  const panel = await open(page, 'Notes of an AI');
  await panel.getByRole('button', { name: 'Build revision 0' }).click();
  await expect(panel).toContainText('Building');
  service.finish({ report: { ...REPORT, concerns: [{ id: '1', kind: 'design', title: 'Found by the studio' }] } });
  const own = panel.getByRole('region', { name: 'Design notes' });
  const ai = panel.getByRole('region', { name: 'Noted by an AI' });
  await expect(own.getByRole('listitem')).toHaveCount(1);
  await expect(own).not.toContainText('Thin pillar');
  await expect(panel).toContainText('This build does not say which build rules shaped it.');
  await expect(ai).toHaveText('Noted by an AIWhether an AI noted anything could not be read. It broke. The studio tries again.');
  answers = true;
  await expect(ai.getByRole('heading')).toHaveText('Noted by an AI (2)', { timeout: 10_000 });
  await expect(ai).not.toContainText('could not be read.');
  await expect(ai).toContainText('The studio did not check them.');
  await expect(ai).toContainText('1 more cannot be read.');
  await expect(ai.getByRole('listitem').first()).toContainText('From an AI, ');

  await panel.getByRole('button', { name: 'Show in view' }).click();
  await ai.getByRole('button', { name: 'Show the place of: Thin pillar' }).click();
  await expect(ai.getByRole('button', { name: /^Remove the mark/ })).toHaveCount(1);
  await expect(own.getByRole('button', { name: /^Remove the mark/ })).toHaveCount(0);

  await ai.getByRole('button', { name: 'Close the note: Thin pillar' }).click();
  expect(closed).toHaveLength(0); // Not before the second step.
  await ai.getByLabel(/^Why/).fill('It is a sketch');
  await ai.getByRole('button', { name: 'Close it' }).click();
  await expect(ai.getByRole('alert')).toContainText('No answer arrived.');
  await ai.getByRole('button', { name: 'Close it' }).click();
  await expect(ai.getByRole('heading')).toHaveText('Noted by an AI (1)');
  expect(closed[0]).toMatchObject({ expected_version: 1, reason: 'It is a sketch' });
  expect(closed[1]).toEqual(closed[0]);
  await ai.getByText('Closed (1)').click();
  await expect(ai).toContainText('Thin pillar. It is a sketch. Closed ');
  // A note that arrives later appears by itself.
  added.push(note('a3', 'Late note'));
  await expect(ai).toContainText('Late note', { timeout: 8000 });
});

test('a concern shows the same place in the drawing and in the model', async ({ page }) => {
  const words = { unclear: 'The edge is blurred.', assumed: 'A flat floor.', settle: 'A sharper drawing.' };
  const concerns = [
    // The front lower corner of the body, whose lowest point is 300 mm above the ground.
    { id: '1', kind: 'unclear', title: 'Lower edge', part: 'body', ...words, value: { amount: 300, unit: 'mm' }, field: 'outline:side', view: 'side', box_mm: [2000, -800, 200, 2400, 800, 400], picture: null },
    { id: '2', kind: 'design', title: 'Frame is close to the ground', part: 'frame', unclear: 'It is 200 mm above it.', assumed: null, settle: null, value: null, field: null, view: null, box_mm: null, picture: null },
  ];
  const service = await fake(page);
  const panel = await open(page, 'Concerns');
  await panel.getByRole('button', { name: 'Build revision 0' }).click();
  await expect(panel).toContainText('Building');
  service.finish({ report: { ...REPORT, concerns } });
  await expect(panel).toContainText('Not complete: Glass is missing. In the rest, 1 check failed. 2 quality concerns.');
  const unclear = panel.getByRole('region', { name: 'Unclear in the drawing' });
  await expect(unclear).toContainText('Load a side drawing to compare.');
  await expect(unclear).toContainText('Show the build in the view to compare.');
  await expect(unclear).toContainText('What was assumedA flat floor.Size300 mm');
  await expect(unclear).toContainText('PlaceX 2000 to 2400, Y −800 to 800, Z 200 to 400 mm');
  await expect(panel.getByRole('region', { name: 'Design notes' })).toContainText('What was foundIt is 200 mm above it.');

  await panel.getByRole('button', { name: 'Show in view' }).click();
  const model = unclear.getByRole('img', { name: 'The place in the model, side' });
  await expect(model).toBeVisible();

  // A picture of 1200 x 400 pixels at 4 mm: the body is green, and one pixel is 4 mm.
  const data = await page.evaluate(() => {
    const canvas = document.createElement('canvas');
    [canvas.width, canvas.height] = [1200, 400];
    const ink = canvas.getContext('2d')!;
    ink.fillStyle = '#fff';
    ink.fillRect(0, 0, 1200, 400);
    ink.fillStyle = '#080';
    ink.fillRect(50, 25, 1050, 275); // X 2200 to -2000, Z 1400 to 300.
    return canvas.toDataURL('image/png').split(',')[1];
  });
  await unclear.getByRole('button', { name: 'Show the place of: Lower edge' }).click();
  await expect(page.getByRole('button', { name: 'Left', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('treeitem', { name: /^Body/ })).toHaveAttribute('aria-selected', 'true');
  // The place is marked in the view until somebody removes the mark.
  // The notice lies over the view, and the smoothed edges of its brown letters can come close to amber.
  const alone = { style: '.export { visibility: hidden }' };
  const marked = async () => (await pixels(page, await page.locator('.canvas-box canvas').first().screenshot(alone), 'amber')).length;
  await expect.poll(marked).toBeGreaterThan(300);
  await unclear.getByRole('button', { name: 'Remove the mark of: Lower edge' }).click();
  await expect.poll(marked).toBe(0);
  await expect(unclear.getByRole('button', { name: /^Remove the mark/ })).toHaveCount(0);
  await page.getByRole('button', { name: 'Drawing', exact: true }).click();
  await page.locator('input[type=file]').setInputFiles({ name: 'invented.png', mimeType: 'image/png', buffer: Buffer.from(data, 'base64') });
  await expect(unclear).toContainText('Set the scale and position of the drawing to compare.');
  for (const [name, value] of [
    ...[['Point A X in pixels', 50], ['Point A Y in pixels', 300], ['Point B X in pixels', 1100], ['Point B Y in pixels', 300]],
    ['Distance from A to B in millimetres', 4200],
  ] as const) await page.getByLabel(String(name)).fill(String(value));
  await page.getByRole('button', { name: 'Set scale' }).click();
  await page.getByLabel('Point A X in millimetres').fill('2200');
  await page.getByLabel('Point A Z in millimetres').fill('300');
  await page.getByLabel('Point A Z in millimetres').blur();
  const drawing = unclear.getByRole('img', { name: 'The place in the side drawing' });
  await expect(drawing).toBeVisible();

  // X falls to the right. The place is centred at X 2200, Z 300, which is the corner of the body in both pictures.
  const green = ([r, g, b]: number[]) => g > 100 && r < 60 && b < 60;
  await expect.poll(async () => green(await near(drawing, 0.54, 0.44))).toBe(true);
  for (const [x, y] of [[0.46, 0.44], [0.54, 0.56], [0.46, 0.56]]) {
    expect(await near(drawing, x, y), `drawing at ${x}, ${y}`).toEqual([255, 255, 255]);
  }
  const empty = await near(model, 0.46, 0.44);
  expect(await near(model, 0.46, 0.56)).toEqual(empty);
  expect(await near(model, 0.54, 0.44)).not.toEqual(empty);
  // Below the body is the frame, which starts 200 mm further back.
  expect(await near(model, 0.54, 0.56)).toEqual(empty);
  await unclear.getByRole('button', { name: 'Go to input for: Lower edge' }).click();
  await expect(page.getByRole('button', { name: 'Trace outline' })).toBeEnabled();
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

test('the check before a build never promises that the body holds', async ({ page }) => {
  const item = (code: string, sentence: string) => ({ code, field: null, part: 'body', sentence });
  await fake(page, {
    check: { missing: [item('c', 'No drawing shows the doors.')], assumptions: [item('assumed', 'The wall is 30 mm thick.'), item('checked_in_build', 'Whether the body holds is known after the build')] },
  });
  const panel = await open(page, 'Promise');
  const status = panel.getByRole('region', { name: 'Before a build' }).getByRole('status');
  // The service says it in its own words, and it is not one more assumption.
  await expect(status).toHaveText('Revision 0 can be built, but its plan is not complete. Whether the body holds is known after the build.');
  await expect(panel).toContainText('The wall is 30 mm thick.');
  await expect(panel.getByText('Whether the body holds')).toHaveCount(1);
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
  await expect(panel).toContainText('Failed. Stopped at its time limit of 15 minutes. The parts it had finished were not kept, so there is no result.');
  await expect(panel.getByRole('button', { name: 'Show in view' })).toHaveCount(0);
  // A build that notices in time keeps what it has. This is what the generator writes when it is given too few seconds.
  const step = { sentence: 'The assembly and the 3D view could not be written: The export step took over 1 s', part: null, result: 'fail' };
  const parts = [
    { name: 'frame', title: 'Frame', built: true, files: { step: 'frame.step' }, result: 'pass', message: null, checks: 0 },
    { name: 'body', title: 'Body', built: false, files: { step: null }, result: 'fail', message: 'it took too long to build', checks: 0 },
  ];
  const artifacts = ['frame.step', 'report.json'].map((name) => ({ name, artifact_id: 'a', size_bytes: 1 }));
  service.finish({ error: null, report: { result: 'fail', parts, checks: [step], files: {} }, artifacts });
  await expect(panel).toContainText('Not complete: Body is missing. In the rest, 1 check failed.');
  const lost = panel.getByRole('region', { name: 'Missing parts' });
  await expect(lost).toContainText('Body: It took too long to build.');
  await expect(lost).toContainText('Finished: Frame.');
  await expect(panel).toContainText('It has no 3D model.');
  // A report without a verdict is not a good one.
  service.finish({ checks: undefined, error: null, report: { files: {} } });
  await expect(panel).toContainText('Built. The service does not say whether its checks passed.');
});

test('a computer that cannot build says why before anybody presses', async ({ page }) => {
  const service = await fake(page, { available: false, missing: 'The vehicle generator is not part of this build of VES.' });
  const panel = await open(page, 'Unavailable');
  await expect(panel).toContainText('This computer cannot build vehicles. The vehicle generator is not part of this build of VES.');
  await expect(panel.getByRole('button', { name: 'Build revision 0' })).toBeDisabled();
  expect(service.seen).toEqual([]); // The quick check would only say the same.
});

test('the real service says why a new project cannot be built', async ({ page }) => {
  // Its vehicle generator may be missing. Then that is the reason, and otherwise the project has no sizes yet.
  const { job_types } = await (await page.request.get('/v1/capabilities')).json();
  const { available, missing } = job_types.find((t: { name: string }) => t.name === 'vehicle-build');
  if (!available) expect(missing).toBeTruthy();
  const panel = await open(page, 'Today');
  await expect(panel).toContainText(
    available ? 'Revision 0 cannot be built yet.' : `This computer cannot build vehicles. ${missing}`,
  );
  await expect(panel.getByRole('button', { name: 'Build revision 0' })).toBeDisabled();
});

test('an older service says that it cannot build yet', async ({ page }) => {
  await page.route('**/v1/capabilities', (r) => r.fulfill({ json: { job_types: [] } }));
  const panel = await open(page, 'Older');
  await expect(panel).toContainText('This version of the service cannot build vehicles yet.');
  await expect(panel.getByRole('button', { name: 'Build revision 0' })).toBeDisabled();
});

test('a concern shows the part of a drawing that the report gives, without a scale or a place', async ({ page }) => {
  const data = await page.evaluate(() => {
    const canvas = document.createElement('canvas');
    [canvas.width, canvas.height] = [1200, 400];
    const ink = canvas.getContext('2d')!;
    ink.fillStyle = '#fff';
    ink.fillRect(0, 0, 1200, 400);
    ink.fillStyle = '#080';
    ink.fillRect(900, 100, 60, 40);
    return canvas.toDataURL('image/png').split(',')[1];
  });
  const file = Buffer.from(data, 'base64');
  const sha256 = `sha256:${createHash('sha256').update(file).digest('hex')}`;
  const none = { part: null, unclear: null, assumed: null, settle: null, value: null, field: null, view: null, box_mm: null };
  const concerns = [
    { ...none, id: '1', kind: 'unclear', title: 'Two lines meet', picture: { sha256, box_px: [900, 100, 960, 140] } },
    { ...none, id: '2', kind: 'unclear', title: 'Past the edge', picture: { sha256, box_px: [1300, 100, 1360, 140] } },
    { ...none, id: '1', kind: 'design', title: 'Only a sentence', picture: null },
  ];
  const service = await fake(page);
  const panel = await open(page, 'Pixels');
  await panel.getByRole('button', { name: 'Build revision 0' }).click();
  await expect(panel).toContainText('Building');
  service.finish({ report: { ...REPORT, concerns } });
  const unclear = panel.getByRole('region', { name: 'Unclear in the drawing' });
  await expect(unclear).toContainText('The drawing that was used is not in this project. Load it to compare.');
  await expect(unclear.getByRole('figure')).toHaveCount(2);
  const notes = panel.getByRole('region', { name: 'Design notes' });
  await expect(notes).toContainText('Only a sentence');
  await expect(notes.getByRole('figure')).toHaveCount(0);

  await page.getByRole('button', { name: 'Front', exact: true }).click();
  await page.getByRole('button', { name: 'Drawing', exact: true }).click();
  await page.locator('input[type=file]').setInputFiles({ name: 'invented.png', mimeType: 'image/png', buffer: file });
  const drawing = unclear.getByRole('img', { name: 'The place in the drawing' });
  await expect(drawing).toBeVisible(); // Only one of the two places is in this picture.
  await expect(unclear.getByRole('listitem').filter({ hasText: 'Past the edge' })).toContainText('The place lies outside this drawing.');
  // The frame is 90 x 60 or a little more of the picture, with the green field in its middle.
  const green = ([r, g, b]: number[]) => g > 100 && r < 60 && b < 60;
  await expect.poll(async () => green(await near(drawing, 0.5, 0.5))).toBe(true);
  for (const [x, y] of [[0.05, 0.5], [0.95, 0.5], [0.5, 0.05], [0.5, 0.95]]) {
    expect(await near(drawing, x, y), `drawing at ${x}, ${y}`).toEqual([255, 255, 255]);
  }
});
