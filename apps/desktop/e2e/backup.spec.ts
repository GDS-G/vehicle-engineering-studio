import { expect, test, type Page } from './test';

/** Stands in for the desktop shell. It passes requests to the real service, and answers a backup with the next of `answers`. */
async function shell(page: Page, answers: unknown[]) {
  await page.addInitScript((given) => {
    const asked: unknown[] = [];
    const invoke = async (command: string, args: { method: string; path: string; body?: string }) => {
      if (command === 'api_request') {
        const { method, path, body } = args;
        const response = await fetch(path, { method, body, headers: body ? { 'content-type': 'application/json' } : undefined });
        return { status: response.status, body: await response.text() };
      }
      if (command !== 'back_up') throw `${command} is not part of this test.`;
      asked.push(args);
      const answer = given[asked.length - 1] as { after?: number; report?: object | null; refused?: object; failed?: string };
      await new Promise((done) => setTimeout(done, answer.after ?? 300));
      if (answer.failed) throw answer.failed;
      if (answer.refused) throw { status: 409, body: JSON.stringify({ error: answer.refused }) };
      return answer.report && JSON.stringify(answer.report);
    };
    Object.assign(window, { isTauri: true, asked, __TAURI_INTERNALS__: { invoke } });
  }, answers);
  await page.goto('/');
  await page.getByText('Settings and disk space').click();
  return page.getByRole('region', { name: 'Backup' });
}
const report = { status: 'ok', backup: 'E:\\backups\\mine.zip', size_bytes: 2_500_000, projects: 2, drawings: 1, damage: [] };
const asked = (page: Page) => page.evaluate(() => (window as unknown as { asked: { name: string; allowDamaged: boolean }[] }).asked);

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
  await expect(page.getByRole('button', { name: 'All projects' })).toBeVisible();
  await expect(news.getByRole('alert')).toHaveText('No backup was saved. The disk is full.');
  await news.getByRole('button', { name: 'Close' }).click();
  await expect(news).toHaveCount(0);

  await page.getByRole('button', { name: 'All projects' }).click();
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
