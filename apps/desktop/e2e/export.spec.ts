import { readFileSync } from 'node:fs';
import path from 'node:path';
import type { Instance, Part } from '../src/api';
import { glb } from './glb';
import { difference } from './pixels';
import { expect, QUEUE, test, type Page } from './test';

const notice = (page: Page) => page.getByTestId('notice');
const note = (page: Page) => page.getByRole('status', { name: 'Export in the view' });
const item = (page: Page, name: string) => page.getByRole('treeitem', { name: new RegExp(`^${name}`) });

async function create(page: Page, name: string) {
  await page.goto('/');
  await page.getByLabel('New project').fill(name);
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('revision')).toHaveText('Revision 0');
  return page.url().split('/').pop()!;
}
/** Left, right, top and bottom of one part on the screen. Nothing else may be in front of it. */
async function outline(page: Page, name: string) {
  const canvas = page.locator('canvas');
  const pictures = [];
  for (let i = 0; i < 2; i++) {
    await page.mouse.move(0, 0);
    pictures.push(await canvas.screenshot());
    await item(page, name).locator('.eye').click();
  }
  const { x, y } = await difference(page, pictures[0], pictures[1]);
  return [...x, ...y];
}
const gap = (a: number[], b: number[]) => Math.max(...a.map((value, i) => Math.abs(value - b[i])));

test('an export replaces the placeholders at the same size and place, and says what it shows', async ({ page }) => {
  test.setTimeout(90_000);
  const id = await create(page, 'Show an export');
  await page.getByRole('button', { name: 'Load synthetic sample' }).click();
  await expect(notice(page)).toContainText('Loaded the synthetic sample', { timeout: 30_000 });
  const { assembly, revision } = await (await page.request.get(`/v1/projects/${id}/snapshot`)).json();
  const boxes = (assembly.instances as Instance[]).flatMap((each) => {
    const { bounds } = (assembly.parts as Part[]).find((part) => part.part_id === each.part_id)!;
    return bounds ? [{ ...each, low: bounds.minimum_mm, high: bounds.maximum_mm }] : [];
  });

  // This service has no Blender, so its export jobs and their files are stand-ins.
  const job = (more: object, preliminary: unknown = 0) => ({
    ...{ job_id: crypto.randomUUID(), project_id: id, job_type: 'blender-export', status: 'succeeded' },
    ...{ base_revision: revision, new_revision: null, params: {}, node_id: null, error: null, cancel_requested: false },
    ...{ created_at: new Date().toISOString(), attempts: 1, max_attempts: 3, timeout_s: 600 },
    artifacts: [{ name: 'assembly.glb', artifact_id: '0'.repeat(64), size_bytes: 1 }],
    report: { status: 'pass', preliminary_parts: preliminary },
    ...more,
  });
  const list = [job({}, 2), job({}), job({}), job({}), job({}, null), job({}), job({})];
  const [good, large, damaged, wrong, , mixed, forged] = list.map((each) => each.job_id);
  const files: Record<string, { status?: number; body: Buffer } | { status: number; json: object }> = {
    [good]: { body: Buffer.from(glb(boxes)) },
    [large]: { body: Buffer.from(glb(boxes, { scale: 1.1 })) },
    [damaged]: { status: 409, json: { error: { code: 'artifact_corrupt', message: 'The stored file is damaged' } } },
    [wrong]: { body: Buffer.from('not a model at all, only text') },
    // One piece with normals and one without, which cannot become one shape.
    [mixed]: {
      body: Buffer.from(
        glb(boxes.slice(0, 1), {
          json: { meshes: [{ primitives: [{ attributes: { POSITION: 0 } }, { attributes: { POSITION: 0, NORMAL: 0 } }] }] },
        }),
      ),
    },
    // The loader uses the second JSON, which links to another file.
    [forged]: { body: Buffer.from(glb(boxes, { second: { buffers: [{ byteLength: 72, uri: '/leak.bin' }] } })) },
  };
  const leaks: string[] = [];
  page.on('request', (request) => request.url().includes('leak') && leaks.push(request.url()));
  await page.route('**/jobs', (route) => route.fulfill({ json: list }));
  await page.route('**/artifacts/assembly.glb', (route) => route.fulfill(files[route.request().url().split('/').at(-3)!]));

  // The windscreen is tilted and three levels deep, so a wrong axis or parent would move it.
  await item(page, 'windscreen').click();
  await page.getByRole('button', { name: 'Isolate' }).click();
  await page.keyboard.press('Escape');
  await page.getByRole('tab', { name: 'Jobs' }).click();
  const show = page.getByRole('button', { name: 'Show in view' });
  await expect(show).toHaveCount(7);
  const placeholder = await outline(page, 'windscreen');
  await expect(page.locator('.legend')).toContainText('Placeholder solids');

  await show.nth(0).click();
  await expect(notice(page)).toHaveText(`The view shows the export of revision ${revision}.`);
  await expect(note(page)).toContainText('PRELIMINARY TEST2 parts use values from drawings that are not final.');
  await expect(note(page)).toContainText(`Export of revision ${revision}.`);
  await expect(note(page)).toContainText('See-through placeholders: 1.'); // The wiring harness has no size.
  await expect(note(page)).not.toContainText('changed since');
  await expect(page.locator('.legend')).not.toContainText('Placeholder');
  expect(gap(await outline(page, 'windscreen'), placeholder)).toBeLessThanOrEqual(2);

  // A file at the wrong scale must look wrong.
  await page.getByRole('button', { name: 'Show in view' }).nth(0).click();
  await expect(note(page)).not.toContainText('PRELIMINARY');
  expect(gap(await outline(page, 'windscreen'), placeholder)).toBeGreaterThan(10);

  // Another client moves the part. Its shape follows, and the note says so.
  const screen = (assembly.instances as Instance[]).find((each) => each.slug === 'windscreen')!;
  const [x, y, z] = screen.transform.translation_mm;
  const moved = await page.request.post(`/v1/projects/${id}/commands`, {
    data: {
      ...{ schema_version: '1.1', project_id: id, base_revision: revision, idempotency_key: crypto.randomUUID() },
      operation: 'attach_component',
      args: { ...screen, transform: { ...screen.transform, translation_mm: [x, y, z + 100] } },
    },
  });
  expect(moved.ok(), await moved.text()).toBe(true);
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(note(page)).toContainText(`The project has changed since. Parts are placed as in revision ${revision + 1}.`);

  await note(page).getByRole('button', { name: 'Show placeholders' }).click();
  await expect(note(page)).toHaveCount(0);
  await expect(page.locator('.legend')).toContainText('Placeholder solids');

  // Files that cannot be shown leave the view alone.
  for (const [row, reason] of [
    [2, 'The stored file is damaged'],
    [3, 'It is not a GLB file.'],
    [4, 'Its report does not count the preliminary parts.'],
    [5, 'The pieces of one part do not fit together.'],
    [6, 'The file is damaged or incomplete.'],
  ] as const) {
    await show.nth(row).click();
    await expect(notice(page)).toHaveText(`The export could not be shown. ${reason}`);
    await expect(note(page)).toHaveCount(0);
  }
  expect(leaks).toEqual([]);
});

test('several placed parts are exported by Blender and shown where the project has them', async ({ page }) => {
  // Continuous integration installs the tools on Linux and sets the last variable, so it cannot skip this.
  const { VES_BLENDER_PATH, VES_GLTF_VALIDATOR_PATH, VES_REQUIRE_BLENDER } = process.env;
  test.skip(!VES_REQUIRE_BLENDER && !(VES_BLENDER_PATH && VES_GLTF_VALIDATOR_PATH), 'Blender is not set up');
  test.setTimeout(240_000);
  const id = await create(page, 'Export with Blender');
  await page.getByRole('tab', { name: 'Jobs' }).click();
  await page.getByRole('button', { name: 'New job' }).click();
  const form = page.getByRole('form', { name: 'New job' });
  const rim = path.resolve(import.meta.dirname, '../../../fixtures/cad/rim.json');
  await form.getByLabel('Recipe file').setInputFiles({ name: 'rim.json', mimeType: 'application/json', buffer: readFileSync(rim) });
  await form.getByRole('button', { name: 'Start job' }).click();
  await expect(page.getByRole('row', { name: /^Build CAD part .* Succeeded/ })).toBeVisible(QUEUE);
  await page.getByRole('button', { name: /^Place at origin/ }).click();
  await expect(notice(page)).toContainText('at the origin in revision 2');

  // Another client places three more: turned about each axis, and one carried by another.
  const first = (await (await page.request.get(`/v1/projects/${id}/snapshot`)).json()).assembly.instances[0] as Instance;
  const half = Math.SQRT1_2;
  const places = [
    { slug: 'turned-up', at: [900, 100, 200], q: [half, 0, 0, half] },
    { slug: 'turned-left', at: [-800, 0, 400], q: [0, 0, half, half] },
    { slug: 'carried', at: [0, 300, 700], q: [0, Math.sin(0.3), 0, Math.cos(0.3)], parent: 'turned-left' },
  ];
  const ids: Record<string, string> = {};
  for (const [i, { slug, at, q, parent }] of places.entries()) {
    ids[slug] = crypto.randomUUID();
    const sent = await page.request.post(`/v1/projects/${id}/commands`, {
      data: {
        ...{ schema_version: '1.1', project_id: id, base_revision: 2 + i, idempotency_key: crypto.randomUUID() },
        operation: 'attach_component',
        args: {
          ...{ instance_id: ids[slug], slug, part_id: first.part_id, part_revision: first.part_revision },
          ...{ parent_id: parent ? ids[parent] : null, transform: { translation_mm: at, rotation_xyzw: q } },
        },
      },
    });
    expect(sent.ok(), await sent.text()).toBe(true);
  }
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 5');

  // Measured one at a time, from the side and from above, so that no part hides another.
  const names = ['synthetic-rim', ...places.map((place) => place.slug)];
  const outlines = async () => {
    const found: Record<string, number[]> = {};
    for (const view of ['Left', 'Top']) {
      await page.getByRole('button', { name: view, exact: true }).click();
      for (const name of names) {
        // A part hides and shows with what it carries, so hide that first. It comes back with its carrier.
        if (name === 'turned-left') await item(page, 'carried').locator('.eye').click();
        found[`${view} ${name}`] = await outline(page, name);
      }
    }
    return found;
  };
  const placeholders = await outlines();
  await page.getByRole('button', { name: 'New job' }).click();
  await form.getByRole('combobox', { name: 'Job' }).selectOption('blender-export');
  await form.getByRole('button', { name: 'Start job' }).click();
  await page.getByRole('button', { name: 'Show in view' }).click(QUEUE);
  await expect(notice(page)).toHaveText('The view shows the export of revision 5.');
  await expect(note(page)).toContainText('Export of revision 5.');
  await expect(note(page)).not.toContainText('placeholders:');
  const shapes = await outlines();
  // A round rim touches all sides of its box, except where the box is tilted and its corners stick out.
  for (const [name, box] of Object.entries(placeholders)) {
    if (!name.endsWith('carried')) expect(gap(shapes[name], box), name).toBeLessThanOrEqual(2);
    else {
      const middle = ([a, b, c, d]: number[]) => [(a + b) / 2, (c + d) / 2];
      expect(gap(middle(shapes[name]), middle(box)), name).toBeLessThanOrEqual(2);
    }
  }
});
