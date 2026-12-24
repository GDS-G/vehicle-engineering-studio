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
