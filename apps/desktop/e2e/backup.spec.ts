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
      asked.push({ command, ...args });
      await new Promise((done) => setTimeout(done, 300));
      const answer = given[asked.length - 1] as { report?: object | string | null; refused?: object; failed?: string };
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
const asked = (page: Page) => page.evaluate(() => (window as unknown as { asked: { command: string; name: string; stamp: string; allowDamaged: boolean }[] }).asked);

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

test('the browser studio names the command instead', async ({ page }) => {
  await page.goto('/');
  await page.getByText('Settings and disk space').click();
  const backup = page.getByRole('region', { name: 'Backup' });
  await expect(backup).toContainText('ves backup');
  await expect(backup.getByRole('button')).toHaveCount(0);
});

test('a restore says first what happens, and where the projects from before are', async ({ page }) => {
  const kept = 'C:\\data\\projects before 2026-12-25 15.30';
  const backup = await shell(page, [{ report: null }, { report }, { report }, { report: kept }]);
  const choose = backup.getByRole('button', { name: 'Restore a backup' });
  await choose.click();
  await expect(backup.getByRole('status')).toContainText('Nothing changes yet.');
  await expect(backup.getByRole('button', { name: 'Back up all projects' })).toBeDisabled();
  await expect(choose).toBeEnabled();
  await choose.click();
  const notice = backup.getByRole('group', { name: 'Restore this backup' });
  const now = await page.evaluate(async () => (await (await fetch('/v1/projects?limit=500')).json()).length);
  await expect(notice).toContainText('has 2 projects.');
  // Other tests can add projects meanwhile.
  const shown = Number(/The studio has (\d+) project/.exec(await notice.innerText())![1]);
  expect(shown).toBeLessThanOrEqual(now);
  await expect(notice).toContainText('Your present projects are not deleted.');
  await expect(notice.getByRole('button', { name: 'Keep my present projects' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(notice).toHaveCount(0);
  expect((await asked(page)).map((each) => each.command)).toEqual(['choose_backup', 'choose_backup']);

  await choose.click();
  const loaded = page.waitForEvent('load');
  await notice.getByRole('button', { name: 'Restore 2 projects' }).click();
  await expect(notice.getByRole('status')).toContainText('your projects stay as they are');
  const [, , , last] = await asked(page);
  expect(last).toMatchObject({ command: 'restore_backup', allowDamaged: false });
  expect(last.stamp).toMatch(/^\d{4}-\d\d-\d\d \d\d\.\d\d$/);
  await loaded;
  await expect(backup.getByRole('status')).toContainText('The projects from before are not deleted.');
  await expect(backup.getByRole('status')).toContainText(kept);
  await page.reload();
  await page.getByText('Settings and disk space').click();
  await expect(choose).toBeVisible();
  await expect(backup.getByRole('status')).toHaveCount(0);
});

test('a restore that fails says so, and a damaged backup lists what it lacks', async ({ page }) => {
  const damage = ['job 56 cannot be read'];
  const backup = await shell(page, [
    { refused: { code: 'backup_invalid', message: 'Not a usable backup: damaged or incomplete file' } },
    { report: { ...report, status: 'damaged', damage } },
    { failed: 'Your projects are as before. The disk is full.' },
  ]);
  await backup.getByRole('button', { name: 'Restore a backup' }).click();
  await expect(backup.getByRole('alert')).toHaveText('Nothing was restored. Not a usable backup: damaged or incomplete file');
  await backup.getByRole('button', { name: 'Restore a backup' }).click();
  await expect(backup.getByRole('alert')).toHaveCount(0);
  await expect(backup.getByRole('list', { name: 'Missing in the backup' }).getByRole('listitem')).toHaveText(damage);
  await backup.getByRole('button', { name: 'Restore 2 projects' }).click();
  await expect(backup.getByRole('alert')).toHaveText('Nothing was restored. Your projects are as before. The disk is full.');
  expect((await asked(page))[2]).toMatchObject({ command: 'restore_backup', allowDamaged: true });
});
