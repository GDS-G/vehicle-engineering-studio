import { execFileSync } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import path from 'node:path';
import { ownStudio } from './own';
import { expect, test, type Page } from './test';

const { HOME, data } = ownStudio(4182);

/** What an AI client proposes. The command line counts as one. */
function propose(text: string, more: object = { unchecked: 'A person looks' }) {
  const repo = path.resolve(import.meta.dirname, '../../..');
  const python = process.env.VES_PYTHON ?? path.join(repo, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
  const file = path.join(data(), 'rule.json');
  writeFileSync(file, JSON.stringify({ text, decided_by: 'team', idempotency_key: crypto.randomUUID(), ...more }));
  const out = execFileSync(python, ['-m', 'ves.cli', '--data-dir', data(), 'propose-build-rule', file], { cwd: repo });
  return JSON.parse(String(out));
}
async function rules(page: Page) {
  await page.goto(HOME);
  await page.getByText(/^Build rules:/).click();
  return page.locator('details.rules');
}

test('a person adds, changes and withdraws a rule', async ({ page }) => {
  const box = await rules(page);
  const own = box.getByRole('listitem').filter({ hasText: 'kept on this computer' });
  await expect(box.getByRole('listitem').filter({ hasText: 'The front edge of the roof is one even curve' })).toContainText(
    'The studio checks: The edge bends one way, no dent over 0.05 mm, no kink over 0.5°. The limits are only proposed. For: body.',
  );
  await expect(own).toHaveCount(0);
  await expect(box.getByRole('button', { name: /^Withdraw/ })).toHaveCount(0); // Public rules stay as they are.
  await box.getByRole('button', { name: 'Add a rule' }).click();
  await box.getByLabel('Rule', { exact: true }).fill('The hood ends at the glass.');
  await box.getByLabel('How to check it').fill('Look from the side.');
  // The first answer gets lost. The second try must not make a second rule.
  await page.route('**/v1/build-rules', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    await route.fetch();
    await route.abort();
  });
  await box.getByRole('button', { name: 'Save rule' }).click();
  await expect(box.getByRole('alert')).toContainText('No answer arrived.');
  await page.unroute('**/v1/build-rules');
  await box.getByRole('button', { name: 'Save rule' }).click();
  await expect(box.getByRole('status')).toHaveText('Added rule L1.');
  await expect(own).toHaveCount(1);
  await expect(own).toContainText('Not checked by the studio: A person looks.');
  await expect(own).toContainText('Decided by the owner, kept on this computer, version 1');

  await own.getByRole('button', { name: 'Change rule L1' }).click();
  await box.getByLabel('Rule', { exact: true }).fill('The hood ends under the glass.');
  await box.getByRole('button', { name: 'Save change' }).click();
  await expect(own).toContainText('The hood ends under the glass.');
  await expect(own).toContainText('version 2');

  await own.getByRole('button', { name: 'Withdraw rule L1' }).click();
  await own.getByRole('button', { name: 'Withdraw it' }).click();
  await expect(own).toHaveCount(0);
});

test('a proposal of an AI waits for the person, who decides about what they read', async ({ page }) => {
  const seam = { check: { kind: 'seam_width', gap_mm: 4, tolerance_mm: 0.5 }, limits_basis: 'proposed', parts: ['front-door'] };
  const { rule_id: id } = propose('Door gaps are 4 mm.', seam);
  const other = propose('Mirrors are round.');
  const box = await rules(page);
  await expect(box.locator('summary')).toContainText('2 to decide');
  const waiting = box.getByRole('region', { name: 'Proposed rules' });
  const door = waiting.getByRole('listitem').filter({ hasText: 'Door gaps' });
  await expect(door).toContainText('Width of the gap, gap 4 mm, plus or minus 0.5 mm. The limits are only proposed. For: front-door.');

  // Another window changes it after this one has shown it.
  const { text: _, ...rest } = seam as Record<string, unknown>;
  const change = { ...rest, text: 'Door gaps are 9 mm.', decided_by: 'team', expected_version: 1, idempotency_key: crypto.randomUUID() };
  expect((await page.request.put(`${HOME}/v1/build-rules/${id}`, { data: change })).ok()).toBe(true);
  await door.getByRole('button', { name: `Confirm rule ${id}` }).click();
  await expect(box.getByRole('alert')).toContainText('This rule has changed meanwhile.');
  await expect(door).toContainText('Door gaps are 9 mm.');
  await expect(box.locator('summary')).toContainText('2 to decide');

  await door.getByRole('button', { name: `Change rule ${id}` }).click();
  await door.getByLabel('Rule', { exact: true }).fill('Door gaps are 3.5 mm.');
  await door.getByLabel('Limit: gap (mm)').fill('3.5');
  await door.getByRole('button', { name: 'Save change' }).click();
  await expect(door).toContainText('gap 3.5 mm, plus or minus 0.5 mm');
  await door.getByRole('button', { name: `Confirm rule ${id}` }).click();
  await expect(box.getByRole('status')).toHaveText(`Rule ${id} applies from now on.`);
  await expect(box.getByRole('region', { name: 'Rules', exact: true }).getByRole('listitem').filter({ hasText: 'Door gaps' })).toHaveCount(1);

  await waiting.getByRole('button', { name: `Reject rule ${other.rule_id}` }).click();
  await waiting.getByRole('button', { name: 'Reject it' }).click();
  await expect(waiting).toHaveCount(0);
  await expect(box).not.toContainText('Mirrors are round.');
});
