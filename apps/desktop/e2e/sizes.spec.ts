import { expect, test, type Page } from './test';

async function open(page: Page, name: string) {
  await page.goto('/');
  await page.getByLabel('New project').fill(name);
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('revision')).toHaveText('Revision 0');
  return page.getByRole('region', { name: 'Vehicle specification' });
}
const snapshot = async (page: Page) =>
  (await page.request.get(`/v1/projects/${page.url().split('/').pop()}/snapshot`)).json();
/** A command of somebody else, on the latest revision. */
async function command(page: Page, schema_version: string, operation: string, args: object) {
  const { project_id, revision } = await snapshot(page);
  const reply = await page.request.post(`/v1/projects/${project_id}/commands`, {
    headers: { origin: new URL(page.url()).origin },
    data: { schema_version, project_id, base_revision: revision, idempotency_key: crypto.randomUUID(), operation, args },
  });
  expect(reply.ok(), await reply.text()).toBe(true);
}
const size = (page: Page, name: string) => page.getByLabel(`${name} in millimetres`, { exact: true });
const revision = (page: Page, n: number) => expect(page.getByTestId('revision')).toHaveText(`Revision ${n}`);

test('sizes are entered, corrected and saved, and unknown ones keep their reason', async ({ page }) => {
  const spec = await open(page, 'Sizes');
  await spec.getByRole('button', { name: 'Set sizes' }).click();
  const save = spec.getByRole('button', { name: 'Save sizes' });
  await expect(save).toBeDisabled();
  await spec.getByRole('textbox', { name: 'Name' }).fill('Invented');
  await spec.getByRole('textbox', { name: 'Where the sizes come from' }).fill('Invented for a test.');
  await size(page, 'Length').fill('4200');
  await size(page, 'Wheelbase').fill('2500');
  await size(page, 'Front overhang').fill('800');

  // The fourth length is only offered.
  await expect(size(page, 'Rear overhang')).toHaveValue('');
  await spec.getByRole('button', { name: 'Use 900 mm' }).click();
  await expect(size(page, 'Rear overhang')).toHaveValue('900');
  await expect(spec.getByRole('textbox', { name: 'Where the sizes come from' })).toHaveValue(
    'Invented for a test. Rear overhang calculated from the other lengths.',
  );
  // Only what the service refuses blocks saving.
  await size(page, 'Length').fill('2400');
  await expect(spec).toContainText('The wheelbase must be shorter than the length.');
  await expect(save).toBeDisabled();
  await size(page, 'Length').fill('4200');
  await spec.getByLabel('Why height is unknown').fill('Not measured');
  await spec.getByLabel('Why rear track is unknown').fill('');
  await expect(save).toBeDisabled();
  await spec.getByLabel('Why rear track is unknown').fill('No source');
  expect((await snapshot(page)).revision).toBe(0);
  await size(page, 'Length').press('Enter');
  await revision(page, 1);
  await expect(save).toHaveCount(0);
  await expect(spec).toContainText('Unknown. Not measured');
  const saved = (await snapshot(page)).vehicle_spec;
  expect(saved).toMatchObject({ name: 'Invented', length_mm: 4200, rear_overhang_mm: 900, height_mm: null, track_mm: null });
  expect(saved.unknown_reasons).toMatchObject({ height_mm: 'Not measured', rear_track_mm: 'No source' });

  // Editing keeps the identity of the vehicle.
  await spec.getByRole('button', { name: 'Edit sizes' }).click();
  await size(page, 'Height').fill('1400');
  await save.click();
  await revision(page, 2);
  const later = (await snapshot(page)).vehicle_spec;
  expect(later).toMatchObject({ vehicle_id: saved.vehicle_id, height_mm: 1400 });
  expect(later.unknown_reasons).not.toHaveProperty('height_mm');
  // An earlier revision shows its own sizes, and cannot be edited.
  await page.getByRole('tab', { name: 'Revisions' }).click();
  await page.getByRole('button', { name: 'View revision 1' }).click();
  await expect(spec).toContainText('Unknown. Not measured');
  await expect(spec.getByRole('button')).toHaveCount(0);
});

test('sizes that do not fit together are saved with a warning, and tyre sizes may stay empty', async ({ page }) => {
  const spec = await open(page, 'Tyres');
  await spec.getByRole('button', { name: 'Set sizes' }).click();
  await spec.getByRole('textbox', { name: 'Name' }).fill('Invented');
  await spec.getByRole('textbox', { name: 'Where the sizes come from' }).fill('Test');
  for (const [name, value] of [['Length', 4203.5], ['Wheelbase', 2500], ['Front overhang', 800], ['Rear overhang', 900], ['Width', 1700], ['Front track', 1720]]) {
    await size(page, String(name)).fill(String(value));
  }
  const length = 'The length is 4203.5 mm, but wheelbase plus overhangs are 4200 mm: 3.5 mm less.';
  const track = 'The track is 1720 mm, wider than the vehicle with 1700 mm.';
  for (const words of [length, track]) await expect(spec).toContainText(`${words} You can save it like this.`);
  await expect(spec.getByLabel('Why tyre width is unknown')).toHaveCount(0);
  await expect(spec.getByText('Not given. A build then leaves out the wheel openings and the frame.')).toHaveCount(2);
  await spec.getByRole('combobox', { name: 'Construction' }).selectOption('Ladder frame');
  await expect(spec.getByText('Not given. A build then leaves out the wheel openings.')).toHaveCount(2);
  const save = spec.getByRole('button', { name: 'Save sizes' });
  await save.click();
  await revision(page, 1);
  for (const words of [length, track, 'Tyre widthNot given']) await expect(spec).toContainText(words);

  await spec.getByRole('button', { name: 'Edit sizes' }).click();
  await spec.getByRole('textbox', { name: 'Rim diameter in inches' }).fill('20');
  await size(page, 'Tyre diameter').fill('508');
  await expect(spec).toContainText('The tyre must be larger than the rim, which is 508 mm.');
  await expect(save).toBeDisabled();
  await size(page, 'Tyre diameter').fill('640');
  await size(page, 'Tyre width').fill('205');
  await save.click();
  await revision(page, 2);
  const saved = await snapshot(page);
  expect(saved).toMatchObject({ schema_version: '1.5', vehicle_spec: { tyre_diameter_mm: 640, tyre_width_mm: 205, length_mm: 4203.5, front_track_mm: 1720 } });
  await expect(spec).toContainText('Tyre width205 mm');
});

test('typed sizes survive another selection, and leaving asks first', async ({ page }) => {
  test.setTimeout(60_000);
  const spec = await open(page, 'Unsaved sizes');
  await page.getByRole('button', { name: 'Load synthetic sample' }).click();
  await expect(page.getByRole('contentinfo')).toContainText('Loaded the synthetic sample', { timeout: 30_000 });
  await spec.getByRole('button', { name: /^(Set|Edit) sizes$/ }).click();
  await size(page, 'Height').fill('1234');
  await page.getByRole('treeitem').first().click();
  await expect(spec).toHaveCount(0);
  await page.getByRole('button', { name: 'All projects' }).click();
  await expect(page.getByText('The vehicle sizes are not saved and will be lost.')).toBeVisible();
  await page.getByRole('button', { name: 'Stay' }).click();
  await page.keyboard.press('Escape');
  await expect(size(page, 'Height')).toHaveValue('1234');
  await spec.getByRole('button', { name: 'Discard changes' }).click();
  await page.getByRole('button', { name: 'All projects' }).click();
  await expect(page.getByLabel('New project')).toBeVisible();
});

test('a traced size is compared with a written one, and offered only for an unknown one', async ({ page }) => {
  const spec = await open(page, 'Traced sizes');
  await command(page, '1.3', 'define_outline', {
    outline_id: crypto.randomUUID(), slug: 'side-outline', view: 'side', use: 'silhouette', closed: true,
    points: [[2000, 200], [2000, 1500], [-2000, 1500], [-2000, 200]], corners: [0, 1, 2, 3], provenance: 'Invented',
  });
  await page.getByRole('button', { name: 'Refresh' }).click();
  await revision(page, 1);
  await spec.getByRole('button', { name: 'Set sizes' }).click();
  await size(page, 'Length').fill('3850');
  await expect(spec).toContainText('Side outline: 4000 mm, +150 mm (+3.9 %)');
  await expect(spec.getByRole('button', { name: /^Use/ })).toHaveCount(1); // Only for the height.
  await spec.getByRole('button', { name: 'Use 1500 mm' }).click();
  await expect(size(page, 'Height')).toHaveValue('1500');
  await expect(size(page, 'Length')).toHaveValue('3850');
  await expect(spec.getByRole('textbox', { name: 'Where the sizes come from' })).toHaveValue('Height taken from the drawing.');
  await size(page, 'Height').fill('1480');
  await expect(spec.getByRole('textbox', { name: 'Where the sizes come from' })).toHaveValue('');
});

test('sizes that somebody else changed are not overwritten', async ({ page }) => {
  const spec = await open(page, 'Shared sizes');
  const reasons = Object.fromEntries(
    ['width_mm', 'height_mm', 'wheelbase_mm', 'front_overhang_mm', 'rear_overhang_mm', 'track_mm', 'rim_diameter_in'].map((k) => [k, 'Test']),
  );
  const theirs = { vehicle_id: crypto.randomUUID(), name: 'Invented', length_mm: 4200, unknown_reasons: reasons, provenance: 'Test' };
  await command(page, '1.0', 'set_vehicle_spec', theirs);
  await page.getByRole('button', { name: 'Refresh' }).click();
  await revision(page, 1);
  await spec.getByRole('button', { name: 'Edit sizes' }).click();
  await size(page, 'Height').fill('1400');
  await command(page, '1.0', 'set_vehicle_spec', { ...theirs, width_mm: 1700, height_mm: 1390, provenance: 'Test. Width from sheet 7.' });
  const save = spec.getByRole('button', { name: 'Save sizes' });
  await save.click(); // On the old revision, so the service refuses it.
  await expect(spec).toContainText('Somebody else changed the vehicle sizes while you changed yours.');
  await expect(save).toBeDisabled();
  await expect(spec).toContainText('Both changed: Height.');
  await spec.getByRole('button', { name: 'Put my changes on them' }).click();
  await expect(size(page, 'Width')).toHaveValue('1700');
  await expect(size(page, 'Height')).toHaveValue('1400');
  await save.click();
  await revision(page, 3);
  expect((await snapshot(page)).vehicle_spec).toMatchObject({
    ...{ width_mm: 1700, height_mm: 1400, length_mm: 4200, provenance: 'Test. Width from sheet 7.' },
  });

  // A lost answer, with the refresh lost too. The next try finds the own save and names nobody.
  await spec.getByRole('button', { name: 'Edit sizes' }).click();
  await size(page, 'Rear track').fill('1500');
  await page.route('**/commands', async (route) => {
    await route.fetch();
    await route.abort();
  });
  await page.route('**/snapshot*', (route) => route.abort());
  await save.click();
  await expect(spec.getByRole('alert')).toContainText('It is not certain that this was saved.');
  await page.unroute('**/commands');
  await page.unroute('**/snapshot*');
  await size(page, 'Rear track').fill('1510');
  await save.click();
  await revision(page, 4);
  await expect(spec).not.toContainText('Somebody else');
  await save.click();
  await revision(page, 5);
  expect((await snapshot(page)).vehicle_spec.rear_track_mm).toBe(1510);
});

test('a value put back after a lost save stays put back', async ({ page }) => {
  const spec = await open(page, 'Put back');
  await spec.getByRole('button', { name: 'Set sizes' }).click();
  await spec.getByRole('textbox', { name: 'Name' }).fill('Invented');
  await spec.getByRole('textbox', { name: 'Where the sizes come from' }).fill('Test');
  await size(page, 'Rear track').fill('1400');
  const save = spec.getByRole('button', { name: 'Save sizes' });
  await save.click();
  await revision(page, 1);
  await spec.getByRole('button', { name: 'Edit sizes' }).click();
  await size(page, 'Rear track').fill('1500');
  const source = spec.getByRole('textbox', { name: 'Where the sizes come from' });
  await source.fill('Test WRONG');
  await page.route('**/commands', async (route) => {
    await route.fetch();
    await route.abort();
  });
  await page.route('**/snapshot*', (route) => route.abort());
  await save.click();
  await expect(spec.getByRole('alert')).toContainText('It is not certain that this was saved.');
  await page.unroute('**/commands');
  await page.unroute('**/snapshot*');
  await size(page, 'Rear track').fill('1400');
  await source.fill('Test');
  await expect(save).toBeEnabled(); // The project may hold 1500 by now.
  await save.click();
  await revision(page, 2);
  await expect(spec).not.toContainText('Somebody else');
  await expect(size(page, 'Rear track')).toHaveValue('1400');
  await save.click();
  await revision(page, 3);
  expect((await snapshot(page)).vehicle_spec).toMatchObject({ rear_track_mm: 1400, provenance: 'Test' });
});

test('sizes can be saved after a rollback to before the first ones', async ({ page }) => {
  const spec = await open(page, 'Rolled back');
  const vehicle_id = crypto.randomUUID();
  const reasons = Object.fromEntries(
    ['length_mm', 'width_mm', 'height_mm', 'wheelbase_mm', 'front_overhang_mm', 'rear_overhang_mm', 'track_mm', 'rim_diameter_in'].map((k) => [k, 'Test']),
  );
  await command(page, '1.0', 'set_vehicle_spec', { vehicle_id, name: 'Invented', unknown_reasons: reasons, provenance: 'Test' });
  await command(page, '1.2', 'rollback', { revision: 0 });
  await page.getByRole('button', { name: 'Refresh' }).click();
  await revision(page, 2);
  await spec.getByRole('button', { name: 'Set sizes' }).click();
  await spec.getByRole('textbox', { name: 'Name' }).fill('Again');
  await spec.getByRole('textbox', { name: 'Where the sizes come from' }).fill('Test');
  await spec.getByRole('button', { name: 'Save sizes' }).click();
  await revision(page, 3);
  expect((await snapshot(page)).vehicle_spec).toMatchObject({ vehicle_id, name: 'Again' });
});

test('body type, construction and two tracks are saved, and an old single track counts for both', async ({ page }) => {
  const spec = await open(page, 'Tracks');
  const sizes = { width_mm: 1700, track_mm: 1500, length_mm: 4200, wheelbase_mm: 2500, front_overhang_mm: 800, rear_overhang_mm: 900 };
  await command(page, '1.0', 'set_vehicle_spec', {
    ...{ ...sizes, vehicle_id: crypto.randomUUID(), name: 'Invented', provenance: 'Test' },
    unknown_reasons: { height_mm: 'Test', rim_diameter_in: 'Test' },
  });
  await page.getByRole('button', { name: 'Refresh' }).click();
  await revision(page, 1);
  await expect(spec).toContainText('Front track1500 mm');
  await expect(spec).toContainText('ConstructionNot chosen');
  const save = spec.getByRole('button', { name: 'Save sizes' });

  await spec.getByRole('button', { name: 'Edit sizes' }).click();
  await size(page, 'Height').fill('1400');
  await save.click();
  await revision(page, 2);
  let saved = await snapshot(page);
  expect(saved.vehicle_spec).toMatchObject({ track_mm: 1500, height_mm: 1400 });
  expect(saved.schema_version).not.toBe('1.4');

  await spec.getByRole('button', { name: 'Edit sizes' }).click();
  await spec.getByRole('combobox', { name: 'Body type' }).selectOption('Pickup');
  await spec.getByRole('combobox', { name: 'Construction' }).selectOption('Ladder frame');
  await size(page, 'Rear track').fill('1520');
  await size(page, 'Length').fill('4200.8'); // Rounded figures may differ by up to 1 mm.
  await save.click();
  await revision(page, 3);
  saved = await snapshot(page);
  const now = { body_type: 'pickup', construction: 'ladder', front_track_mm: 1500, rear_track_mm: 1520, track_mm: null, length_mm: 4200.8 };
  expect(saved).toMatchObject({ schema_version: '1.4', vehicle_spec: now });
  await expect(spec).toContainText('Body typePickup');

  // All of it can be taken back.
  await spec.getByRole('button', { name: 'Edit sizes' }).click();
  await spec.getByRole('combobox', { name: 'Construction' }).selectOption('Not chosen');
  await size(page, 'Rear track').fill('');
  await save.click();
  await revision(page, 4);
  saved = await snapshot(page);
  expect(saved.vehicle_spec.construction ?? null).toBeNull();
  expect(saved.vehicle_spec).toMatchObject({ front_track_mm: 1500, unknown_reasons: { track_mm: 'Not entered yet' } });
});
