import { expect, test } from './test';

const NEW = { name: 'Open a sample car' };

test('a new user finds three steps and opens an invented car', async ({ page }) => {
  await page.route('**/v1/projects?limit=*', (route) => route.fulfill({ json: [] }));
  await page.goto('/');
  await expect(page.getByRole('listitem')).toHaveCount(3);
  await page.getByRole('button', NEW).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 8');
  await expect(page.getByText('Sample car', { exact: true }).first()).toBeVisible();
  const project = await (await page.request.get(`/v1/projects/${page.url().split('/').pop()}/snapshot`)).json();
  expect(project.vehicle_spec).toMatchObject({ length_mm: 4780, provenance: 'Invented sample. Not a real or planned vehicle' });
  expect(project.outlines).toHaveLength(7);

  await page.getByRole('button', { name: 'Go to Build' }).click();
  await expect(page.getByRole('tab', { name: 'Build' })).toBeFocused();
  // The test's folder lies in a Git checkout, which the check names. The car itself is complete.
  const check = page.getByRole('region', { name: 'Before a build' });
  await expect(check).toContainText(/Nothing missing was found|can be built/);
  await expect(check).not.toContainText('is not given');
});

test('a lost answer does not make a second sample car or a second outline', async ({ page }) => {
  await page.goto('/');
  // The list has projects from other tests or none, so the steps can be closed or open.
  const steps = page.locator('details', { hasText: 'First steps' });
  if (!(await steps.getAttribute('open').then((v) => v !== null))) await page.getByText('First steps').click();
  let id = '';
  const lose = async (url: RegExp, after: number) => {
    let left = after;
    await page.route(url, async (route) => {
      if (route.request().method() !== 'POST' || left-- !== 0) return route.fallback();
      const answer = await route.fetch();
      id ||= (await answer.json()).project_id ?? '';
      await route.abort();
    });
  };
  await lose(/\/v1\/projects$/, 0);
  await lose(/\/commands$/, 3);
  for (let i = 0; i < 2; i++) {
    await page.getByRole('button', NEW).click();
    await expect(page.getByRole('alert').filter({ hasText: 'The sample car is not complete.' })).toBeVisible();
  }
  await page.getByRole('button', NEW).click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 8');
  expect(page.url()).toContain(id);
  const project = await (await page.request.get(`/v1/projects/${id}/snapshot`)).json();
  expect(project.outlines).toHaveLength(7);
});

test('the steps stay open while the sample car is not complete, and it then cannot be built', async ({ page }) => {
  let empty = true;
  await page.route('**/v1/projects?limit=*', (route) => (empty ? route.fulfill({ json: [] }) : route.fallback()));
  let left = 5;
  await page.route(/\/commands$/, (route) => (left-- > 0 ? route.fallback() : route.abort()));
  await page.goto('/');
  // Other tests load the sample car at the same time, so this is the project that this page made.
  const made = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().endsWith('/v1/projects'));
  await page.getByRole('button', NEW).click();
  const { project_id: id } = await (await made).json();
  const failed = page.getByRole('alert').filter({ hasText: 'The sample car is not complete.' });
  await expect(failed).toBeVisible();
  empty = false;
  const again = page.waitForResponse('**/v1/projects?limit=*');
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await again;
  await expect(page.getByRole('row').nth(1)).toBeVisible();
  await expect(failed).toBeVisible();

  const project = await (await page.request.get(`/v1/projects/${id}/snapshot`)).json();
  expect(project.revision).toBe(5);
  expect(project.vehicle_spec ?? null).toBeNull();
  await page.getByLabel('Search projects').fill(id);
  await page.getByRole('row').getByRole('button', { name: 'Sample car' }).click();
  await expect(page.getByRole('heading', { name: 'Next: set the sizes' })).toBeVisible();
  await page.locator('.start').getByRole('button', { name: 'Set sizes' }).click();
  await expect(page.getByLabel('Length in millimetres', { exact: true })).toBeFocused();
});

test('sizes alone lead to the side view', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('New project').fill('Only sizes');
  await page.getByRole('button', { name: 'Create project' }).click();
  await page.getByRole('button', { name: 'Set sizes' }).click();
  await page.getByRole('textbox', { name: 'Name', exact: true }).fill('Invented');
  await page.getByRole('textbox', { name: 'Where the sizes come from' }).fill('Invented for a test.');
  await page.getByLabel('Length in millimetres', { exact: true }).fill('4000');
  await page.getByRole('button', { name: 'Save sizes' }).click();
  await page.getByRole('button', { name: 'Open the side view' }).click();
  await expect(page.getByRole('button', { name: 'Left', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('button', { name: 'Drawing', exact: true })).toHaveAttribute('aria-pressed', 'true');
});
