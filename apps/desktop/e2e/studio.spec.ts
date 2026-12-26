import { createHash, randomUUID } from 'node:crypto';
import { rmSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import type { Instance, Part } from '../src/api';
import { expect, QUEUE, test, type Page } from './test';

const row = (page: Page, name: string) =>
  page.getByRole('treeitem', { name: new RegExp(`^${name}(,|$)`) });
const counts = (page: Page) => page.getByTestId('finding-counts');
const notice = (page: Page) => page.getByTestId('notice');
const y = (page: Page) => page.getByLabel('Y position in millimetres');

async function openSample(page: Page, name: string) {
  await page.goto('/');
  await page.getByLabel('New project').fill(name);
  await page.getByRole('button', { name: 'Create project' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 0');
  await page.getByRole('button', { name: 'Load synthetic sample' }).click();
  await expect(notice(page)).toContainText('Loaded the synthetic sample', { timeout: 30_000 });
  await expect(counts(page)).toHaveText(/1 error\s+2 warnings/);
  return page.url().split('/').pop()!;
}
async function snapshot(page: Page, id: string) {
  return (await page.request.get(`/v1/projects/${id}/snapshot`)).json();
}
/** Another client moves an instance, using the same API. */
async function moveElsewhere(page: Page, id: string, slug: string, at: number[]) {
  const project = await snapshot(page, id);
  const item = project.assembly.instances.find((i: { slug: string }) => i.slug === slug);
  const answer = await page.request.post(`/v1/projects/${id}/commands`, {
    data: {
      schema_version: '1.1',
      project_id: id,
      base_revision: project.revision,
      idempotency_key: crypto.randomUUID(),
      operation: 'attach_component',
      args: { ...item, transform: { ...item.transform, translation_mm: at } },
    },
  });
  expect(answer.ok()).toBe(true);
}
const positionOf = async (page: Page, id: string, slug: string) =>
  (await snapshot(page, id)).assembly.instances.find((i: { slug: string }) => i.slug === slug).transform
    .translation_mm;

test('move a part, watch findings, recover from a stale edit', async ({ page }) => {
  const id = await openSample(page, 'Main workflow');
  const start = (await snapshot(page, id)).revision;

  await row(page, 'wheel-fl').click();
  await y(page).fill('62');
  await expect(page.getByText('Preview only')).toBeVisible();
  expect((await snapshot(page, id)).revision, 'a preview must not commit').toBe(start);

  await page.getByRole('button', { name: 'Apply move' }).click();
  await expect(notice(page)).toHaveText(`Moved wheel-fl in revision ${start + 1}. Findings: 1 new.`);
  await expect(counts(page)).toContainText('2 errors');
  await expect(page.getByRole('row', { name: /12 mm \(limit 1 mm\).*wheel-fl/ })).toBeVisible();

  // Someone else saves first, so this move is based on an old revision.
  await y(page).fill('50');
  await moveElsewhere(page, id, 'wheel-fl', [0, 55, 0]);
  await page.getByRole('button', { name: 'Apply move' }).click();
  const alert = page.getByRole('alert').filter({ hasText: 'The project changed while you were editing' });
  await expect(alert).toBeVisible();
  await expect(alert.getByRole('row', { name: `Revision ${start + 2} 0 55 0` })).toBeVisible();
  await expect(alert.getByRole('row', { name: 'Your move 0 50 0' })).toBeVisible();
  expect(await positionOf(page, id, 'wheel-fl'), 'the stale move must not land').toEqual([0, 55, 0]);

  await alert.getByRole('button', { name: `Apply to revision ${start + 2}` }).click();
  await expect(alert).toBeHidden();
  await expect(counts(page)).toHaveText(/1 error\s+2 warnings/);
  expect(await positionOf(page, id, 'wheel-fl')).toEqual([0, 50, 0]);

  // History shows every change, and an old revision opens read-only with its own findings.
  await page.getByRole('tab', { name: 'Revisions' }).click();
  await expect(
    page.getByRole('row', { name: new RegExp(`^${start + 3} .*20\\d\\d.* Attach or move Moved wheel-fl by 0, −5, 0 mm`) }),
  ).toBeVisible();
  await page.getByRole('row', { name: new RegExp(`^${start + 1} `) }).getByRole('button', { name: 'View' }).click();
  await expect(page.getByText('Read-only.')).toBeVisible();
  await expect(counts(page)).toContainText('2 errors');
  await expect(y(page)).toHaveValue('62');
  await expect(y(page)).not.toBeEditable();
  await page.getByRole('button', { name: 'Return to latest' }).first().click();
  await expect(y(page)).toHaveValue('50');

  await page.getByRole('button', { name: 'All projects' }).click();
  await page.getByRole('button', { name: 'Main workflow', exact: true }).click();
  await expect(page.getByTestId('revision')).toHaveText(`Revision ${start + 3}`);
});

test('a lost answer never applies a move twice', async ({ page }) => {
  const id = await openSample(page, 'Lost answer');
  const start = (await snapshot(page, id)).revision;
  await row(page, 'wheel-rr').click();
  await y(page).fill('50');

  // The API saves the move, but the answer never reaches the page.
  let dropped = false;
  await page.route('**/commands', async (route) => {
    if (dropped) return route.continue();
    dropped = true;
    await route.fetch();
    return route.abort();
  });
  await page.getByRole('button', { name: 'Apply move' }).click();
  await expect(page.getByRole('heading', { name: 'Move not confirmed' })).toBeVisible();
  await page.getByRole('button', { name: 'Check again' }).click();
  await expect(notice(page)).toHaveText(`Moved wheel-rr in revision ${start + 1}. Findings: 1 cleared.`);
  expect((await snapshot(page, id)).revision).toBe(start + 1);
});

test('sample loading continues after a lost answer without repeating a command', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('New project').fill('Interrupted sample');
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('revision')).toHaveText('Revision 0');
  let commands = 0;
  await page.route('**/commands', async (route) => {
    // The service saves this command, but its answer never arrives.
    if (++commands !== 50) return route.fallback();
    await route.fetch();
    await route.abort('connectionreset');
  });
  await page.getByRole('button', { name: 'Load synthetic sample' }).click();
  await expect(notice(page)).toHaveText('Sample loading stopped. The VES API did not answer.');
  await expect(page.getByText(/The sample is incomplete: 49 of \d+ commands were saved/)).toBeVisible();
  await page.getByRole('button', { name: 'Continue loading' }).click();
  await expect(notice(page)).toContainText('Loaded the synthetic sample', { timeout: 30_000 });
  // One more request than commands, and still one revision for each command.
  await expect(page.getByTestId('revision')).toHaveText(`Revision ${commands - 1}`);
  await expect(counts(page)).toHaveText(/1 error\s+2 warnings/);
});

test('the window reuses its connections', async ({ page }) => {
  // On Windows a new connection can fail with ERR_NO_BUFFER_SPACE, so one for each request is a risk.
  const devtools = await page.context().newCDPSession(page);
  await devtools.send('Network.enable');
  const connections: number[] = [];
  devtools.on('Network.responseReceived', ({ response }) => {
    if (response.url.includes('/v1/')) connections.push(response.connectionId);
  });
  await openSample(page, 'Connections');
  expect(connections.length).toBeGreaterThan(50);
  expect(new Set(connections).size).toBeLessThanOrEqual(6); // The most Chromium opens to one server.
});

test('tree, visibility, picking and measuring', async ({ page }) => {
  await openSample(page, 'View tools');

  await page.getByLabel('Search the assembly').fill('door');
  await expect(page.getByRole('treeitem')).toHaveCount(4); // Two doors and their two ancestors.
  await page.getByLabel('Search the assembly').fill('');

  await row(page, 'wiring-harness').click();
  const inspector = page.getByRole('complementary', { name: 'Inspector' });
  await expect(inspector).toContainText('Unknown. Routing has not been designed');

  // Isolate one part, clear the selection, then pick it in the 3D view.
  await row(page, 'roof').click();
  await page.getByRole('button', { name: 'Isolate' }).click();
  await expect(page.getByText('33 hidden')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(inspector.getByRole('heading', { name: 'View tools' })).toBeVisible();
  const canvas = page.locator('canvas');
  await canvas.click();
  await expect(row(page, 'roof')).toHaveAttribute('aria-selected', 'true');
  await page.getByRole('button', { name: 'Show all' }).click();
  await expect(page.getByText('33 hidden')).toBeHidden();

  // Front wheel origins sit at y = 730 and y = -730. Exploding must not change the distance.
  await page.getByRole('slider', { name: 'Explode' }).fill('0.5');
  await page.getByRole('button', { name: 'Measure' }).click();
  const origin = page.getByRole('button', { name: 'Use selected part’s origin' });
  await row(page, 'wheel-fl').click();
  await origin.click();
  await row(page, 'wheel-fr').click();
  await origin.click();
  await expect(page.getByLabel('Measurement')).toContainText('1460 mm');
});

test('the whole edit works from the keyboard', async ({ page }) => {
  const id = await openSample(page, 'Keyboard');
  const start = (await snapshot(page, id)).revision;
  await page.getByLabel('Search the assembly').focus();
  await page.keyboard.press('Tab');
  await expect(row(page, 'frame')).toBeFocused();
  await page.keyboard.press('ArrowDown'); // Selects the focused row.
  await page.keyboard.press('ArrowDown');
  await expect(row(page, 'arm-fl')).toBeFocused();
  await page.keyboard.press('ArrowLeft');
  await expect(row(page, 'arm-fl')).toHaveAttribute('aria-expanded', 'false');
  await y(page).focus();
  await page.keyboard.press('Shift+ArrowUp');
  await expect(y(page)).toHaveValue('430');
  await page.keyboard.press('Escape');
  await expect(y(page)).toHaveValue('420');
  // Type key by key. "420." equals the saved number but must stay as typed.
  await page.keyboard.press('End');
  await page.keyboard.type('.');
  await expect(y(page)).toHaveValue('420.');
  await expect(page.getByRole('button', { name: 'Apply move' })).toBeDisabled();
  await page.keyboard.type('5');
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('revision')).toHaveText(`Revision ${start + 1}`);
  expect(await positionOf(page, id, 'arm-fl')).toEqual([1300, 420.5, 20]);
});

test('generation steps, jobs and rollback from another client', async ({ page }) => {
  test.setTimeout(240_000);
  const id = await openSample(page, 'Generation');
  const start = (await snapshot(page, id)).revision;
  const post = async (route: string, data: object) => {
    const answer = await page.request.post(`/v1/projects/${id}/${route}`, {
      data: { schema_version: '1.2', project_id: id, idempotency_key: crypto.randomUUID(), ...data },
    });
    expect(answer.ok(), await answer.text()).toBe(true);
  };
  const node = { kind: 'test', generator: 'mock', generator_version: '1' };
  const hull = { ...node, node_id: 'hull', parameters: { checkpoint_label: 'Hull built' } };
  await post('commands', { base_revision: start, operation: 'define_node', args: hull });
  const skin = { ...node, node_id: 'skin', inputs: ['hull'] };
  await post('commands', { base_revision: start + 1, operation: 'define_node', args: skin });
  await page.getByRole('button', { name: 'Refresh' }).click();

  await page.getByRole('tab', { name: 'Generation' }).click();
  await expect(page.getByRole('row', { name: /^hull Needs building/ })).toBeVisible();
  await expect(page.getByRole('row', { name: /^skin Needs building.*hull$/ })).toBeVisible();

  await page.getByRole('tab', { name: 'Jobs' }).click();
  await expect(page.getByText('No jobs.')).toBeVisible();
  // This job saves nothing. It goes first, because the next one saves a revision when it finishes.
  await post('jobs', { base_revision: start + 2, job_type: 'mock', params: { fail: true } });
  await expect(page.getByRole('row', { name: /mock Failed.*The mock job was asked to fail/ })).toBeVisible(QUEUE);
  // The first refresh after the job fails. The next poll must try again.
  await page.route('**/snapshot', (route) => route.fulfill({ status: 503, body: '{"detail":"busy"}' }), { times: 1 });
  await post('jobs', { base_revision: start + 2, node_id: 'hull' });
  // The finished job saved a checkpoint, and the window follows it without a manual refresh.
  await expect(page.getByRole('row', { name: new RegExp(`mock Succeeded hull.*Saved revision ${start + 3}\\. 1 file`) })).toBeVisible(QUEUE);
  await expect(page.getByTestId('revision')).toHaveText(`Revision ${start + 3}`);

  await page.keyboard.press('ArrowRight'); // Wraps round to the first tab.
  await expect(page.getByRole('tab', { name: 'Findings' })).toBeFocused();
  await page.getByRole('tab', { name: 'Generation' }).click();
  await expect(page.getByRole('row', { name: /^hull Up to date/ })).toBeVisible();
  await expect(page.getByRole('row', { name: /^skin Needs building/ })).toBeVisible();

  await post('commands', { base_revision: start + 3, operation: 'rollback', args: { revision: start } });
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByText('No generation steps.')).toBeVisible();
  await page.getByRole('tab', { name: 'Revisions' }).click();
  await expect(
    page.getByRole('row', {
      name: new RegExp(`^${start + 4} .* Roll back Removed generation step hull. Removed generation step skin`),
    }),
  ).toBeVisible();
});

test('the start page lists every project and opens one without its ID', async ({ page }) => {
  const create = async (name: string) => {
    const data = { name, creation_key: crypto.randomUUID() };
    return (await (await page.request.post('/v1/projects', { data })).json()).project_id as string;
  };
  // Made by another client, so this window has never opened them.
  const id = await create('Picker sample');
  await create('Picker other');
  await page.goto('/');
  await page.getByLabel('Search projects').fill('picker');
  await expect(page.getByRole('row')).toHaveCount(3); // The heading and two projects.
  await page.getByLabel('Search projects').fill(id);
  await expect(page.getByRole('row')).toHaveCount(2);
  await page.getByRole('button', { name: 'Picker sample' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 0');
  // Opened projects come first from now on.
  await page.getByRole('button', { name: 'All projects' }).click();
  await expect(page.getByRole('row').nth(1)).toContainText('Picker sample');
});

test('the start page with no projects, many projects, a damaged name and no service', async ({ page }) => {
  const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
  let total = 0;
  let down = false;
  await page.route('**/v1/projects?*', (route) => {
    if (down) return route.abort();
    const query = new URL(route.request().url()).searchParams;
    const all = Array.from({ length: total }, (_, n) => ({
      project_id: id(n),
      name: n === 501 ? null : `Project ${n}`,
      revision: n,
    }));
    const after = query.get('after');
    return route.fulfill({
      json: all.filter((p) => !after || p.project_id > after).slice(0, Number(query.get('limit'))),
    });
  });
  await page.goto('/');
  await expect(page.getByText('No projects yet.')).toBeVisible();

  total = 502; // Two pages of the API.
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByRole('row')).toHaveCount(101);
  await page.getByRole('button', { name: 'Show more (402 left)' }).click();
  await expect(page.getByRole('row')).toHaveCount(201);
  await page.getByLabel('Search projects').fill(id(501));
  await expect(page.getByRole('row', { name: `${id(501)} Name cannot be read` })).toBeVisible();
  await expect(page.getByRole('button', { name: id(501) })).toBeVisible();

  down = true;
  await page.getByRole('button', { name: 'Refresh' }).click();
  const alert = page.getByRole('alert').filter({ hasText: 'Projects could not be loaded.' });
  await expect(alert).toContainText('This list is from earlier.');
  down = false;
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(alert).toBeHidden();
});

test('a slow old project list never replaces a newer one', async ({ page }) => {
  const list = (name: string) => [{ project_id: crypto.randomUUID(), name, revision: 0 }];
  let answerFirst = () => {};
  let calls = 0;
  await page.route('**/v1/projects?*', async (route) => {
    calls += 1;
    if (calls === 1) return route.fulfill({ json: list('Start') });
    if (calls > 2) return route.fulfill({ json: list('Newer') });
    await new Promise<void>((resolve) => (answerFirst = resolve));
    return route.fulfill({ json: list('Older') });
  });
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Start' })).toBeVisible();
  const refresh = page.getByRole('button', { name: 'Refresh' });
  await refresh.click();
  await expect.poll(() => calls).toBe(2);
  await refresh.click();
  await expect(page.getByRole('button', { name: 'Newer' })).toBeVisible();
  const late = page.waitForResponse('**/v1/projects?*');
  answerFirst();
  await (await late).finished();
  await page.waitForTimeout(200);
  await expect(page.getByRole('button', { name: 'Newer' })).toBeVisible();
});

test('revision history follows other clients and survives a project that disappears', async ({ page }) => {
  const id = await openSample(page, 'History');
  const start = (await snapshot(page, id)).revision;
  // Revisions made by older builds have no time or command.
  await page.route('**/revisions?*', async (route) => {
    const answer = await route.fetch();
    const rows = await answer.json();
    for (const row of rows) if (row.revision === start - 1) row.created_at = row.operation = null;
    return route.fulfill({ json: rows });
  });
  await page.getByRole('tab', { name: 'Revisions' }).click();
  await expect(page.getByRole('row', { name: new RegExp(`^${start - 1} Not recorded Not recorded `) })).toBeVisible();
  await expect(page.getByRole('row')).toHaveCount(26);
  await page.getByRole('button', { name: 'Show older revisions' }).click();
  await expect(page.getByRole('row')).toHaveCount(51);

  // Another client saves. The list and the window follow without a manual refresh.
  await moveElsewhere(page, id, 'wheel-fl', [0, 55, 0]);
  await expect(page.getByTestId('revision')).toHaveText(`Revision ${start + 1}`);
  await expect(page.getByRole('row', { name: new RegExp(`^${start + 1} .* Moved wheel-fl by 0, 5, 0 mm`) })).toBeVisible();

  // The project disappears. What was loaded stays readable and says that it is old.
  const gone = { status: 404, json: { error: { code: 'not_found', message: 'Project does not exist' } } };
  await page.route(`**/v1/projects/${id}/**`, (route) => route.fulfill(gone));
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByRole('alert')).toContainText(`Showing revision ${start + 1} from earlier.`);
  await expect(page.getByText('Newer revisions could not be loaded. Project does not exist')).toBeVisible();
  await expect(row(page, 'frame')).toBeVisible();
  await page.reload();
  await expect(page.getByRole('heading', { name: 'This project could not be opened' })).toBeVisible();
  await page.getByRole('button', { name: 'All projects' }).click();
  await expect(page.getByRole('heading', { name: 'Projects', exact: true })).toBeVisible();
});

test('a missing file marks only the parts that use its revision', async ({ page }) => {
  const id = await openSample(page, 'Missing file');
  const { assembly, revision } = await snapshot(page, id);
  const wheel = (assembly.parts as Part[]).find((part) => part.slug === 'wheel')!;
  const wheels = (assembly.instances as Instance[]).filter((each) => each.part_id === wheel.part_id);
  expect(wheels.length).toBe(4);

  // Two of the four wheels get a new part revision that needs a stored file. Then the file is lost.
  const bytes = randomUUID();
  const digest = createHash('sha256').update(bytes).digest('hex');
  const file = path.join(process.env.VES_E2E_DATA!, 'artifacts', digest);
  writeFileSync(file, bytes);
  const source = { role: 'report', artifact_id: `sha256:${digest}` };
  const edits = [
    ['define_part', { ...wheel, revision: 2, artifacts: [source] }],
    ...wheels.slice(0, 2).map((each) => ['attach_component', { ...each, part_revision: 2 }]),
  ];
  for (const [i, [operation, args]] of edits.entries()) {
    const base = { schema_version: '1.1', project_id: id, base_revision: revision + i, idempotency_key: randomUUID() };
    const answer = await page.request.post(`/v1/projects/${id}/commands`, { data: { ...base, operation, args } });
    expect(answer.ok(), await answer.text()).toBe(true);
  }
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByTestId('revision')).toHaveText(`Revision ${revision + 3}`);
  await expect(counts(page)).toHaveText(/1 error\s+2 warnings/);
  // The sample already has an error on one of the other wheels.
  const errors = async () => {
    const marked = await Promise.all(wheels.map(({ slug }) => row(page, slug).locator('.mark.error').count()));
    return wheels.flatMap(({ slug }, i) => (marked[i] ? [slug] : []));
  };
  const [first, second, , last] = wheels.map((each) => each.slug);
  expect(await errors()).toEqual([last]);
  rmSync(file);

  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(counts(page)).toHaveText(/^Project:\s+2 errors\s+2 warnings$/);
  const finding = page.getByRole('row', { name: /Missing file wheel revision 2 needs/ });
  await expect(finding.getByRole('button')).toHaveText([first, second]);
  expect(await errors()).toEqual([first, second, last]);
});

test('the proxy refuses other websites and the page never sees the token', async ({ page }) => {
  await page.goto('/');
  const refused = await page.request.post('/v1/projects', {
    headers: { origin: 'https://example.com', 'content-type': 'text/plain' },
    data: '{"name":"x","creation_key":"x"}',
  });
  expect(refused.status()).toBe(403);
  const [request] = await Promise.all([
    page.waitForRequest('**/v1/projects'),
    page.getByLabel('New project').fill('Token check').then(() => page.keyboard.press('Enter')),
  ]);
  expect(await request.headerValue('authorization')).toBeNull();
});
