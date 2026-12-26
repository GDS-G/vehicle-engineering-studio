import { expect, test, type Page } from './test';

/** Stands in for the desktop shell. It passes requests to the real service, and answers the other commands with the next of `answers`. */
async function shell(page: Page, answers: unknown[]) {
  await page.addInitScript((given) => {
    const asked: unknown[] = [];
    const invoke = async (command: string, args: { method: string; path: string; body?: string }) => {
      if (command === 'api_request') {
        const { method, path, body } = args;
        const response = await fetch(path, { method, body, headers: body ? { 'content-type': 'application/json' } : undefined });
        return { status: response.status, body: await response.text() };
      }
      if (command === 'kept_projects') return ['C:\\data\\projects before 2026-12-25 15.30'];
      asked.push({ command, ...args });
      const answer = given[asked.length - 1] as { after?: number; report?: object | string | null; refused?: object; failed?: string };
      await new Promise((done) => setTimeout(done, answer.after ?? 300));
      if (answer.failed) throw answer.failed;
      if (answer.refused) throw { status: 409, body: JSON.stringify({ error: answer.refused }) };
      return typeof answer.report === 'object' ? answer.report && JSON.stringify(answer.report) : answer.report;
    };
    Object.assign(window, { isTauri: true, asked, __TAURI_INTERNALS__: { invoke } });
  }, answers);
  await page.goto('/');
  await page.getByText('Settings and disk space').click();
  return page.getByRole('region', { name: 'Backup' });
}
const report = { status: 'ok', backup: 'E:\\backups\\mine.zip', created_at: '2026-12-24T10:00:00+00:00', size_bytes: 2_500_000, projects: 2, drawings: 1, damage: [] };
const asked = (page: Page) => page.evaluate(() => (window as unknown as { asked: { command: string; key: string; name: string; unreadable: boolean; stamp: string; allowDamaged: boolean }[] }).asked);

test('a backup says where it is, and changing your mind says nothing', async ({ page }) => {
  const backup = await shell(page, [{ report: null }, { report }]);
  const button = backup.getByRole('button', { name: 'Back up all projects' });
  await button.click();
  await expect(backup.getByRole('status')).toContainText('Choose a place');
  await expect(button).toBeDisabled();
  await expect(button).toBeEnabled();
  await expect(backup.getByRole('status')).toHaveCount(0);
  await expect(backup.getByRole('alert')).toHaveCount(0);
  await button.click();
  await expect(backup).toContainText('Saved and checked: 2 projects, 1 drawing, ');
  await expect(backup).toContainText('E:\\backups\\mine.zip');
  const [first] = await asked(page);
  expect(first.name).toMatch(/^Studio backup \d{4}-\d\d-\d\d \d\d\.\d\d\.zip$/);
  expect(first.allowDamaged).toBe(false);
});

test('a failed backup is not shown as saved', async ({ page }) => {
  const full = { code: 'no_space', message: 'The disk is full' };
  const backup = await shell(page, [{ report }, { refused: full }, { failed: 'The backup stopped.' }]);
  const button = backup.getByRole('button', { name: 'Back up all projects' });
  await button.click();
  await expect(backup).toContainText('Saved and checked');
  await button.click();
  await expect(backup.getByRole('alert')).toHaveText('No backup was saved. The disk is full');
  await expect(backup).not.toContainText('Saved and checked');
  await button.click();
  await expect(backup.getByRole('alert')).toHaveText('No backup was saved. The backup stopped.');
});

test('damage is listed, and only a click saves the rest', async ({ page }) => {
  const damage = ['drawing sha256:12 of project 34 is missing or damaged', 'job 56 cannot be read'];
  const refused = { code: 'store_damaged', message: `The store is damaged. Use --allow-damaged to continue without: ${damage.join('; ')}` };
  const backup = await shell(page, [{ refused }, { report: { ...report, status: 'damaged', damage } }]);
  await backup.getByRole('button', { name: 'Back up all projects' }).click();
  await expect(backup.getByRole('alert')).toContainText('No backup was saved, because some things on this disk are damaged or missing:');
  await expect(backup.getByRole('listitem')).toHaveText(damage);
  await expect(backup).not.toContainText('--allow-damaged');
  await backup.getByRole('button', { name: 'Save everything else' }).click();
  await expect(backup).toContainText('2 damaged items are not in it.');
  expect((await asked(page)).map((each) => each.allowDamaged)).toEqual([false, true]);
});

test('a backup that ends while the person works elsewhere still says how', async ({ page }) => {
  const taken = { code: 'output_path', message: 'Already exists and is not replaced: E:\\mine.zip' };
  const backup = await shell(page, [{ after: 2500, failed: 'The disk is full.' }, { after: 1500, report }, { refused: taken }]);
  const button = backup.getByRole('button', { name: 'Back up all projects' });
  const settings = page.getByText('Settings and disk space');
  const news = page.getByRole('complementary', { name: 'Backup news' });
  await button.click();
  // Closing the settings must not free the button.
  await settings.click();
  await expect(backup).toHaveCount(0);
  await settings.click();
  await expect(button).toBeDisabled();
  await expect(backup.getByRole('status')).toContainText('You can go on working');
  await page.getByLabel('New project').fill('Opened during a backup');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('button', { name: 'All projects', exact: true })).toBeVisible();
  await expect(news.getByRole('alert')).toHaveText('No backup was saved. The disk is full.');
  await news.getByRole('button', { name: 'Close' }).click();
  await expect(news).toHaveCount(0);

  await page.getByRole('button', { name: 'All projects', exact: true }).click();
  await settings.click();
  await expect(backup.getByRole('alert')).toContainText('The disk is full.');
  await button.click();
  await settings.click();
  await expect(news).toContainText('E:\\backups\\mine.zip');
  // The settings show it as well, so the note goes.
  await settings.click();
  await expect(backup).toContainText('Saved and checked: 2 projects');
  await expect(news).toHaveCount(0);
  await button.click();
  await expect(backup.getByRole('alert')).toHaveText(
    'No backup was saved. There is a file with this name, and a backup never replaces one. Choose another name.',
  );
  expect(await asked(page)).toHaveLength(3);
});

test('the browser studio names the command instead', async ({ page }) => {
  await page.goto('/');
  await page.getByText('Settings and disk space').click();
  const backup = page.getByRole('region', { name: 'Backup' });
  await expect(backup).toContainText('ves backup');
  await expect(backup.getByRole('button')).toHaveCount(0);
});

test('a restore says first what happens, and where the projects from before are', async ({ page }) => {
  const kept = 'C:\\data\\projects before 2026-12-25 15.30';
  const backup = await shell(page, [{ report: null }, { after: 600, report }, { report }, { after: 1000, report: kept }]);
  const choose = backup.getByRole('button', { name: 'Restore a backup' });
  const dialog = page.getByRole('dialog', { name: 'Restore a backup' });
  await choose.click();
  await expect(dialog.getByRole('status')).toContainText('Nothing changes yet.');
  await expect(dialog).toBeHidden(); // No file was chosen.
  // Stopping while the backup is read must not bring the question later.
  await choose.click();
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toBeHidden();
  await page.waitForTimeout(900);
  await expect(dialog).toBeHidden();

  await choose.click();
  await expect(dialog).toContainText('has 2 projects.');
  await expect(dialog).toContainText(/The studio has \d+ projects? now/);
  await expect(dialog).toContainText('Your present projects are not deleted.');
  await expect(dialog.getByRole('button', { name: 'Keep my present projects' })).toBeFocused();
  expect((await asked(page)).map((each) => each.command)).toEqual(['choose_backup', 'choose_backup', 'choose_backup']);
  const loaded = page.waitForEvent('load');
  await dialog.getByRole('button', { name: 'Restore 2 projects' }).click();
  await expect(dialog.getByRole('status')).toContainText('your projects stay as they are');
  // Work that goes on now would end in the projects from before.
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeVisible();
  const last = (await asked(page))[3];
  // The backup that the dialog shows, and not the one from the choice before.
  const keys = (await asked(page)).map((each) => each.key);
  expect(new Set(keys.slice(0, 3)).size).toBe(3);
  expect(last.key).toBe(keys[2]);
  expect(last).toMatchObject({ command: 'restore_backup', allowDamaged: false, unreadable: false });
  expect(last.stamp).toMatch(/^\d{4}-\d\d-\d\d \d\d\.\d\d$/);
  await loaded;
  const news = page.getByRole('complementary', { name: 'Restore news' });
  await expect(news).toContainText('The projects from before are not deleted.');
  await expect(news).toContainText(kept);
  await news.getByRole('button', { name: 'Close' }).click();
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Projects', exact: true })).toBeVisible();
  await expect(news).toHaveCount(0);
});

test('a restore that fails says so, and a damaged backup lists what it lacks', async ({ page }) => {
  const damage = ['job 56 cannot be read'];
  const backup = await shell(page, [
    { refused: { code: 'backup_invalid', message: 'Not a usable backup: damaged or incomplete file' } },
    { report: { ...report, status: 'damaged', damage } },
    { failed: 'Your projects are as before. The disk is full.' },
  ]);
  const choose = backup.getByRole('button', { name: 'Restore a backup' });
  const dialog = page.getByRole('dialog', { name: 'Restore a backup' });
  await choose.click();
  await expect(dialog.getByRole('alert')).toHaveText('Nothing was restored. Not a usable backup: damaged or incomplete file');
  await dialog.getByRole('button', { name: 'Close' }).click();
  await choose.click();
  await expect(dialog.getByRole('list', { name: 'Missing in the backup' }).getByRole('listitem')).toHaveText(damage);
  await expect(dialog.getByRole('alert')).toHaveCount(0);
  await dialog.getByRole('button', { name: 'Restore 2 projects' }).click();
  await expect(dialog.getByRole('alert')).toHaveText('Nothing was restored. Your projects are as before. The disk is full.');
  expect((await asked(page))[2]).toMatchObject({ command: 'restore_backup', allowDamaged: true });
});

test('damaged present projects do not stop a restore', async ({ page }) => {
  const refused = { code: 'present_unreadable', message: 'Database failed: disk image is malformed' };
  const backup = await shell(page, [{ report }, { refused }, { failed: 'Stop here.' }, { report }, { failed: 'Stop here.' }]);
  const choose = backup.getByRole('button', { name: 'Restore a backup' });
  const dialog = page.getByRole('dialog', { name: 'Restore a backup' });
  const restore = dialog.getByRole('button', { name: 'Restore 2 projects' });
  // The list can still be read, but the jobs of a project cannot.
  await choose.click();
  await expect(dialog).toContainText(/The studio has \d+ projects? now/);
  await restore.click();
  await expect(dialog).toContainText('Your present projects cannot all be read');
  await expect(dialog).toContainText('disk image is malformed');
  await expect(dialog).not.toContainText('The studio has');
  await restore.click();
  await expect(dialog.getByRole('alert')).toHaveText('Nothing was restored. Stop here.');
  await dialog.getByRole('button', { name: 'Close' }).click();
  // Not even the list can be read.
  await page.route('**/v1/projects?*', (route) => route.fulfill({ status: 503, json: { error: { code: 'store_error', message: 'Not a database' } } }));
  await page.route('**/v1/projects', (route) => route.fulfill({ status: 503, json: { error: { code: 'store_error', message: 'Not a database' } } }));
  await choose.click();
  await expect(dialog).toContainText('Not a database');
  await restore.click();
  await expect(dialog.getByRole('alert')).toHaveText('Nothing was restored. Stop here.');
  const restores = (await asked(page)).filter((each) => each.command === 'restore_backup');
  expect(restores.map((each) => each.unreadable)).toEqual([false, true, true]);
});

test('an empty studio names the projects that a restore has kept', async ({ page }) => {
  await page.route(/\/v1\/projects(\?|$)/, (route) => route.fulfill({ json: [] }));
  await shell(page, []);
  const kept = page.getByRole('region', { name: 'Projects from before a restore' });
  await expect(kept.getByRole('listitem')).toHaveText(['C:\\data\\projects before 2026-12-25 15.30']);
  await page.unroute(/\/v1\/projects(\?|$)/);
  // The project takes a moment, and this page has a button for all projects as well.
  await page.route(/\/v1\/projects$/, async (route) => {
    await new Promise((done) => setTimeout(done, 500));
    await route.continue();
  });
  await page.getByLabel('New project').fill('One more');
  await page.keyboard.press('Enter');
  await page.getByRole('button', { name: 'All projects', exact: true }).click();
  await expect(page.getByRole('button', { name: 'One more' })).toBeVisible();
  await expect(kept).toHaveCount(0);
});
