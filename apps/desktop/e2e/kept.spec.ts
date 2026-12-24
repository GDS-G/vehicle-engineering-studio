import { readFileSync } from 'node:fs';
import path from 'node:path';
import { expect, QUEUE, test, type Page } from './test';

type Job = { job_id: string; delete_pending: boolean; size_bytes: number; project_name: string | null };
const kept = (page: Page) => page.locator('details.kept');

/** A service with these entries. Deletes are answered by `reply`, which may also change the list. */
async function fake(page: Page, jobs: Job[], more = 0) {
  const deleted: string[] = [];
  const service = { jobs, deleted, status: 200, down: false };
  await page.route('**/v1/kept-files', (route) =>
    service.down
      ? route.abort()
      : route.fulfill({
          json: { jobs: service.jobs, total_jobs: service.jobs.length + more, total_bytes: service.jobs.reduce((sum, j) => sum + j.size_bytes, 0) },
        }),
  );
  await page.route('**/v1/jobs/*/kept-files', (route) => {
    expect(route.request().method()).toBe('DELETE');
    const id = route.request().url().split('/').at(-2)!;
    deleted.push(id);
    if (service.down) return route.abort();
    if (service.status !== 200) return route.fulfill({ status: service.status, json: { error: { code: 'job_active', message: 'The job is running again.' } } });
    service.jobs = service.jobs.filter((j) => j.job_id !== id);
    return route.fulfill({ json: { job_id: id, left_bytes: 0, delete_pending: false } });
  });
  return service;
}
const entry = (n: number, more: object = {}) => ({
  ...{ job_id: `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`, project_id: `10000000-0000-4000-8000-${String(n).padStart(12, '0')}` },
  ...{ project_name: `Project ${n}`, job_type: 'vehicle-build', status: 'failed' as const, base_revision: n, finished_at: '2026-12-24T08:00:00Z' },
  ...{ attempts: 1, size_bytes: 2_000_000 * n, delete_pending: false, error: { code: 'x', message: `Reason ${n}` }, ...more },
});

test('files of a job that really failed are listed and deleted', async ({ page }) => {
  test.setTimeout(120_000);
  const created = await page.request.post('/v1/projects', { data: { name: 'Left over', creation_key: crypto.randomUUID() } });
  const { project_id } = await created.json();
  const recipe = readFileSync(path.resolve(import.meta.dirname, '../../../fixtures/cad/box.json'), 'utf8');
  // One second is too short to load the CAD tools, so this job fails.
  const started = await page.request.post(`/v1/projects/${project_id}/jobs`, {
    headers: { 'content-type': 'application/json' },
    data: Buffer.from(
      `{"schema_version":"1.2","project_id":"${project_id}","base_revision":0,"idempotency_key":"${crypto.randomUUID()}","job_type":"cad-recipe","timeout_s":1,"params":{"recipe":${recipe}}}`,
    ),
  });
  expect(started.ok(), await started.text()).toBe(true);
  const { job_id } = await started.json();
  const list = async () => (await (await page.request.get('/v1/kept-files')).json()).jobs.map((j: Job) => j.job_id);
  await expect.poll(list, QUEUE).toContain(job_id);

  await page.goto('/');
  await kept(page).locator('summary').click();
  const mine = kept(page).getByRole('listitem').filter({ hasText: 'Left over' });
  await expect(mine).toContainText('Build CAD part, revision 0. Failed');
  await expect(mine).toContainText('Stopped after 1 s');
  await mine.getByRole('button', { name: /^Delete/ }).click();
  await mine.getByRole('button', { name: 'Keep' }).click();
  expect(await list()).toContain(job_id);
  await mine.getByRole('button', { name: /^Delete/ }).click();
  await expect(mine).toContainText('They cannot be brought back. The jobs stay in the history.');
  await mine.getByRole('group').getByRole('button', { name: /^Delete/ }).click();
  await expect(mine).toHaveCount(0);
  expect(await list()).not.toContain(job_id);
  const job = await (await page.request.get(`/v1/jobs/${job_id}`)).json();
  expect(job.status).toBe('failed'); // The job itself is still in the history.
});

test('delete all asks once, and takes only what was shown', async ({ page }) => {
  const service = await fake(page, [entry(1), entry(2, { project_name: null, error: null }), entry(3, { delete_pending: true })], 7);
  await page.goto('/');
  await expect(kept(page).locator('summary')).toHaveText('Files left by failed jobs: 10 jobs, 12 MB');
  await kept(page).locator('summary').click();
  await expect(kept(page)).toContainText('Only the newest 3 are shown.');
  const rows = kept(page).getByRole('listitem');
  await expect(rows.nth(0)).toContainText('Project 1');
  await expect(rows.nth(0)).toContainText('Reason 1');
  await expect(rows.nth(1)).toContainText('A project whose name cannot be read');
  await expect(rows.nth(2)).toContainText('In use. Deleted when the studio starts again.');
  await expect(rows.nth(2).getByRole('button')).toHaveCount(0);

  await kept(page).getByRole('button', { name: 'Delete all 2 shown' }).click();
  await expect(kept(page).getByRole('group')).toContainText('Delete the files of 2 jobs, 6 MB?');
  await expect(kept(page).getByRole('button', { name: 'Keep' })).toBeFocused();
  // One more appears while the question is open. Nobody has seen it, so it stays.
  service.jobs = [entry(4), ...service.jobs];
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(rows).toHaveCount(4);
  await kept(page).getByRole('button', { name: 'Delete 6 MB' }).click();
  await expect(rows).toHaveCount(2);
  expect(service.deleted).toEqual([entry(1).job_id, entry(2).job_id]);
  await expect(rows.nth(0)).toContainText('Project 4');
});

test('an entry that another window deleted takes its question with it', async ({ page }) => {
  const service = await fake(page, [entry(1), entry(2), entry(3)]);
  await page.goto('/');
  await kept(page).locator('summary').click();
  const rows = kept(page).getByRole('listitem');
  await rows.nth(1).getByRole('button', { name: /^Delete/ }).click();
  await expect(kept(page).getByRole('button', { name: 'Keep' })).toBeFocused();
  service.jobs = [entry(1), entry(3)];
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(rows).toHaveCount(2);
  await expect(kept(page).getByRole('button', { name: 'Delete all 2 shown' })).toBeVisible();
  await rows.nth(1).getByRole('button', { name: /^Delete/ }).click();
  await kept(page).getByRole('button', { name: 'Delete 6 MB' }).click();
  await expect(rows).toHaveCount(1);
  expect(service.deleted).toEqual([entry(3).job_id]);
});

test('a delete that fails says why, and nothing left shows nothing', async ({ page }) => {
  const service = await fake(page, [entry(1), entry(2)]);
  await page.goto('/');
  await kept(page).locator('summary').click();
  const alert = kept(page).getByRole('alert');
  service.status = 409;
  await kept(page).getByRole('button', { name: 'Delete all 2 shown' }).click();
  await kept(page).getByRole('button', { name: 'Delete 6 MB' }).click();
  await expect(alert).toHaveText('2 times something was not deleted. The job is running again.');
  await expect(kept(page).getByRole('listitem')).toHaveCount(2);

  // Without an answer, the rest is not tried.
  service.deleted.length = 0;
  service.down = true;
  await kept(page).getByRole('button', { name: 'Delete all 2 shown' }).click();
  await kept(page).getByRole('button', { name: 'Delete 6 MB' }).click();
  await expect(alert.first()).toContainText('The list is from earlier.');
  expect(service.deleted).toHaveLength(1);

  service.down = false;
  service.jobs = [];
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Projects' })).toBeVisible();
  await expect(kept(page)).toHaveCount(0);
});

test('files of a job with a damaged record can go, and one that is held open does not stop the others', async ({ page }) => {
  const damaged = { project_id: null, project_name: null, job_type: null, status: null, base_revision: null, finished_at: null, error: null };
  const service = await fake(page, [entry(1), entry(2, damaged)]);
  await page.route(`**/v1/jobs/${entry(1).job_id}/kept-files`, (route) =>
    route.fulfill({ status: 503, json: { error: { code: 'files_in_use', message: 'Another program holds a file open. Try again.' } } }),
  );
  await page.goto('/');
  await kept(page).locator('summary').click();
  const rows = kept(page).getByRole('listitem');
  await expect(rows.nth(1)).toContainText('Project not knownA job whose record cannot be read.4 MB');
  await kept(page).getByRole('button', { name: 'Delete all 2 shown' }).click();
  await kept(page).getByRole('button', { name: 'Delete 6 MB' }).click();
  await expect(kept(page).getByRole('alert')).toHaveText('Something was not deleted. Another program holds a file open. Try again.');
  await expect(rows).toHaveCount(1);
  expect(service.deleted).toEqual([entry(2).job_id]);
});

test('an older service without the list shows nothing about it', async ({ page }) => {
  await page.route('**/v1/kept-files', (route) => route.fulfill({ status: 404, json: { detail: 'Not Found' } }));
  const asked = page.waitForResponse('**/v1/kept-files');
  await page.goto('/');
  await asked;
  await expect(page.getByRole('heading', { name: 'Projects' })).toBeVisible();
  await expect(page.getByText('Files left by failed jobs')).toHaveCount(0);
});
