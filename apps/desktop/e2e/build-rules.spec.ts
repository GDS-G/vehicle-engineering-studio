import { execFileSync } from 'node:child_process';
import { writeFileSync } from 'node:fs';
import path from 'node:path';
import { glb } from './glb';
import { ownStudio } from './own';
import { expect, test, type Page } from './test';

const { HOME, data } = ownStudio(4182);

const repo = path.resolve(import.meta.dirname, '../../..');
const python = process.env.VES_PYTHON ?? path.join(repo, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');

/** What an AI client proposes. The command line counts as one. */
function propose(text: string, more: object = { unchecked: 'A person looks' }) {
  const file = path.join(data(), 'rule.json');
  writeFileSync(file, JSON.stringify({ text, decided_by: 'team', idempotency_key: crypto.randomUUID(), ...more }));
  const out = execFileSync(python, ['-m', 'ves.cli', '--data-dir', data(), 'propose-build-rule', file], { cwd: repo });
  return JSON.parse(String(out));
}
/** Opens the sample car. The first test that needs it makes it. */
async function sample(page: Page) {
  await page.goto(HOME);
  await page.getByRole('button', { name: 'Open a sample car' }).or(page.getByRole('button', { name: /^Sample car/ })).first().click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 8');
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
  await own.getByText('History of rule L1').click();
  const history = own.getByRole('list', { name: 'History of rule L1' }).getByRole('listitem');
  await expect(history).toHaveText([1, 2].map((v) => new RegExp(`^Version ${3 - v}, .*: in force\\. By: a person\\. How: through this window or another program with its access\\.$`)));
  await expect(own).toContainText('This is a trace, not proof of who decided');

  await own.getByRole('button', { name: 'Withdraw rule L1' }).click();
  await own.getByRole('button', { name: 'Withdraw it' }).click();
  await expect(own).toHaveCount(0);
});

test('a proposal of an AI waits for the person, who decides about what they read', async ({ page }) => {
  const seam = { check: { kind: 'seam_width', gap_mm: 4, tolerance_mm: 0.5 }, limits_basis: 'proposed', parts: ['front-door'] };
  const { rule_id: id } = propose('Door gaps are 4 mm.', seam);
  const other = propose('Mirrors are round.');
  const box = await rules(page);
  await expect(box.locator('summary').first()).toContainText('2 to decide');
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
  await expect(door).toContainText('This rule has changed since you read it.');
  await expect(door.getByRole('button')).toHaveCount(1); // No decision before the new text is read.
  await door.getByRole('button', { name: 'I have read it' }).click();
  await expect(box.locator('summary').first()).toContainText('2 to decide');

  await door.getByRole('button', { name: `Change rule ${id}` }).click();
  await door.getByLabel('Rule', { exact: true }).fill('Door gaps are 3.5 mm.');
  await door.getByLabel('Limit: gap (mm)').fill('3.5');
  await door.getByRole('button', { name: 'Save change' }).click();
  await expect(door).toContainText('gap 3.5 mm, plus or minus 0.5 mm');
  await door.getByRole('button', { name: `Confirm rule ${id}` }).click();
  await expect(box.getByRole('status')).toHaveText(`Rule ${id} applies from now on.`);
  const kept = box.getByRole('region', { name: 'Rules', exact: true }).getByRole('listitem').filter({ hasText: 'Door gaps' });
  await expect(kept).toHaveCount(1);
  await kept.getByText(`History of rule ${id}`).click();
  await expect(kept.getByRole('listitem').last()).toHaveText(/^Version 1, .*: proposed\. By: an AI\. How: on the command line\.$/);
  await expect(kept.getByRole('listitem').first()).toHaveText(/^Version 4, .*: in force\. By: a person\. How: through this window or another program with its access\.$/);

  await waiting.getByRole('button', { name: `Reject rule ${other.rule_id}` }).click();
  await waiting.getByRole('button', { name: 'Reject it' }).click();
  await expect(waiting).toHaveCount(0);
  await expect(box).not.toContainText('Mirrors are round.');
});

test('a click cannot decide about a text that arrives with it', async ({ page }) => {
  const plain = { decided_by: 'team', unchecked: 'A person looks' };
  const ids = ['Wipers rest low.', 'Lamps are even.', 'Steps are flat.'].map((text) => propose(text).rule_id as string);
  const box = await rules(page);
  const row = (id: string) => box.getByRole('listitem').filter({ hasText: id });
  const confirm = (id: string) => box.getByRole('button', { name: `Confirm rule ${id}` });
  const press = async (id: string) => {
    const at = (await confirm(id).boundingBox())!;
    await page.mouse.move(at.x + at.width / 2, at.y + at.height / 2);
  };
  const focus = async () => {
    const answer = page.waitForResponse((r) => r.url().endsWith('/v1/build-rules') && r.request().method() === 'GET');
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await answer;
  };
  await expect(confirm(ids[0])).toBeEnabled();
  // The click that brings the window to the front reads the list again, and the text changes under it.
  const change = { ...plain, text: 'Wipers rest high.', expected_version: 1, idempotency_key: crypto.randomUUID() };
  expect((await page.request.put(`${HOME}/v1/build-rules/${ids[0]}`, { data: change })).ok()).toBe(true);
  await press(ids[0]);
  await focus();
  await page.mouse.down();
  await expect(row(ids[0])).toContainText('Wipers rest high.');
  await page.mouse.up();
  await expect(row(ids[0])).toContainText('This rule has changed since you read it.');
  await expect(box.locator('summary').first()).toContainText('3 to decide');

  // A new proposal moves nothing under the pointer into a decision either.
  const late = propose('Hinges are hidden.').rule_id as string;
  await focus();
  await expect(row(late)).toContainText('This rule is new.');
  await expect(confirm(late)).toHaveCount(0);
  // An unchanged list does not cost the click that brings the window to the front.
  await expect(confirm(ids[1])).toBeEnabled();
  await focus();
  await expect(confirm(ids[1])).toBeEnabled({ timeout: 1 });

  // The next entry moves up below the second half of a double click.
  await confirm(ids[1]).dblclick();
  await expect(box.getByRole('status')).toHaveText(`Rule ${ids[1]} applies from now on.`);
  await expect(confirm(ids[2])).toBeEnabled();
  await expect(box.locator('summary').first()).toContainText('3 to decide');
});

test('a proposal that replaces a public rule shows both, and the person reads the newest one first', async ({ page }) => {
  // Public rules never change while the studio runs, so this service is invented.
  const base = { check: null, check_text: null, unchecked: 'A person looks', limits_basis: null, decided_by: 'team', replaced_by: null };
  const old = { ...base, rule_id: 'S1', version: 2, state: 'active', text: 'Seams are 3.2 mm.', parts: [] };
  const next = { ...base, rule_id: 'L9', version: 1, state: 'proposed', text: 'Door gaps are 4 mm.', parts: ['front-door'], replaces: { rule_id: 'S1', version: 1 } };
  const sent: Record<string, unknown>[] = [];
  await page.route('**/v1/build-rules', (r) => r.fulfill({ json: { rules: [{ rule: old, local: false }, { rule: next, local: true }], unreadable: [] } }));
  await page.route('**/v1/build-rules/L9', (r) => {
    sent.push(JSON.parse(r.request().postData()!));
    Object.assign(next, { version: next.version + 1, replaces: sent.at(-1)!.replaces });
    return r.fulfill({ json: next });
  });
  let refuse = true;
  const confirmed: Record<string, unknown>[] = [];
  await page.route('**/v1/build-rules/L9/*', (r) => {
    confirmed.push(JSON.parse(r.request().postData()!));
    if (refuse) return r.fulfill({ status: 409, json: { error: { code: 'stale_version', message: 'Rule L4 already replaces S1 for front-door' } } });
    Object.assign(next, { version: next.version + 1, state: 'active' });
    return r.fulfill({ json: next });
  });
  const box = await rules(page);
  const row = box.getByRole('listitem').filter({ hasText: 'Door gaps' });
  await expect(row).toContainText('This switches off rule S1 for front-door. Rule S1 says: Seams are 3.2 mm.');
  await expect(row).toContainText('Once confirmed, it applies to all vehicles from now on. If you withdraw it later, rule S1 applies again.');
  await expect(row.getByRole('button', { name: 'Confirm rule L9' })).toHaveCount(0);
  await row.getByRole('button', { name: 'I have read rule S1' }).click();
  await row.getByRole('button', { name: 'Confirm rule L9' }).click();
  expect(sent).toHaveLength(1);
  expect(sent[0]).toMatchObject({ text: 'Door gaps are 4 mm.', parts: ['front-door'], expected_version: 1, replaces: { rule_id: 'S1', version: 2 } });
  await expect(box.getByRole('alert')).toContainText('Rule L4 already replaces S1 for front-door.');
  refuse = false;
  await row.getByRole('button', { name: 'Confirm rule L9' }).click();
  await expect(box.getByRole('status')).toHaveText('Rule L9 applies from now on.');
  expect(confirmed[1]).toMatchObject({ expected_version: 2, replaces: { rule_id: 'S1', version: 2 }, vehicle: null });
  await expect(box.getByRole('listitem').filter({ hasText: 'Seams are 3.2 mm.' }).first()).toContainText('Rule L9 counts instead for front-door.');
  await row.getByRole('button', { name: 'Withdraw rule L9' }).click();
  await expect(row).toContainText('Rule S1 applies again.');
});

test('a rule can count for one vehicle only, and says for which', async ({ page }) => {
  const base = { check: null, check_text: null, unchecked: 'A person looks', limits_basis: null, decided_by: 'owner', version: 1, state: 'active', parts: [] };
  const entry = (id: string, text: string, projects: object[] | null, more = {}) => ({ rule: { ...base, rule_id: id, text, ...more }, local: id !== 'S1', projects });
  const [a, b] = [{ project_id: 'a', name: 'Coupe' }, { project_id: 'b', name: 'Coupe, second try' }];
  const list = [
    entry('S1', 'Seams are 3.2 mm.', null),
    entry('L1', 'Seams are 4 mm.', [a], { replaces: { rule_id: 'S1', version: 1 } }),
    entry('L2', 'Low roof.', [a, b], { state: 'proposed' }),
    entry('L3', 'High roof.', []),
  ];
  let sent: Record<string, unknown> = {};
  await page.route('**/v1/projects?*', (r) => r.fulfill({ json: [a, b].map((p) => ({ ...p, revision: 1, updated_at: '2026-01-01T00:00:00Z', created_at: '2026-01-01T00:00:00Z' })) }));
  await page.route('**/v1/build-rules', (r) => {
    if (r.request().method() === 'GET') return r.fulfill({ json: { rules: list, unreadable: [] } });
    sent = JSON.parse(r.request().postData()!);
    list.push(entry('L4', String(sent.text), [b]));
    return r.fulfill({ status: 201, json: list.at(-1)!.rule });
  });
  const box = await rules(page);
  const row = (id: string) => box.getByRole('listitem').filter({ has: page.getByText(id, { exact: true }) });
  await expect(row('S1')).toContainText('Rule L1 counts instead for all parts, for only the vehicle of project “Coupe”.');
  await expect(row('S1')).not.toContainText('Counts for only');
  await expect(row('L1')).toContainText('Counts for only the vehicle of project “Coupe”.');
  await expect(row('L2')).toContainText('Once confirmed, it applies to only the vehicle of projects “Coupe” and “Coupe, second try” from now on.');
  await expect(row('L3')).toContainText('Counts for only one vehicle, which no project has any more.');
  await box.getByRole('button', { name: 'Add a rule' }).click();
  await box.getByRole('textbox', { name: 'Rule', exact: true }).fill('Doors open forward.');
  await expect(box.getByLabel('Counts for')).toHaveValue('');
  await box.getByLabel('Counts for').selectOption({ label: 'only the vehicle of “Coupe, second try”' });
  await box.getByRole('button', { name: 'Save rule' }).click();
  await expect(row('L4')).toContainText('Counts for only the vehicle of project “Coupe, second try”.');
  expect(sent).toMatchObject({ text: 'Doors open forward.', only_project: 'b' });
});

test('the service keeps a rule for one vehicle, and one that stands in for a public rule', async ({ page }) => {
  await sample(page);
  const project = page.url().split('/').pop()!;
  const { rules: before } = await (await page.request.get(`${HOME}/v1/build-rules`)).json();
  const { version, text } = before.find((e: { rule: { rule_id: string } }) => e.rule.rule_id === 'S1').rule;
  const seam = { check: { kind: 'seam_width', gap_mm: 4, tolerance_mm: 0.5 }, limits_basis: 'proposed', replaces: { rule_id: 'S1', version } };
  const { rule_id: id } = propose('Every seam is 4 mm.', { ...seam, only_project: project });
  const box = await rules(page);
  const row = (name: string) => box.getByRole('listitem').filter({ has: page.getByText(name, { exact: true }) });
  await expect(row(id)).toContainText('Counts for only the vehicle of project “Sample car”.');
  await expect(row(id)).toContainText(`This switches off rule S1 for all parts, for only the vehicle of project “Sample car”. Rule S1 says: ${text}`);
  await expect(row('S1')).not.toContainText('counts instead');
  await row(id).getByRole('button', { name: `Confirm rule ${id}` }).click();
  await expect(box.getByRole('status')).toHaveText(`Rule ${id} applies from now on.`);
  await expect(row('S1')).toContainText(`Rule ${id} counts instead for all parts, for only the vehicle of project “Sample car”.`);
  // Changing its text ends nothing else.
  await row(id).getByRole('button', { name: `Change rule ${id}` }).click();
  await row(id).getByLabel('Rule', { exact: true }).fill('Every seam of this car is 4 mm.');
  await row(id).getByRole('button', { name: 'Save change' }).click();
  await expect(row(id)).toContainText('Every seam of this car is 4 mm.');
  await expect(row(id)).toContainText('Counts instead of rule S1 for all parts');
  await expect(row(id)).toContainText('Counts for only the vehicle of project “Sample car”.');
  await row(id).getByRole('button', { name: `Withdraw rule ${id}` }).click();
  await expect(row(id)).toContainText('Rule S1 applies again.');
  await row(id).getByRole('button', { name: 'Withdraw it' }).click();
  await expect(row('S1')).not.toContainText('counts instead');

  await box.getByRole('button', { name: 'Add a rule' }).click();
  await box.getByRole('textbox', { name: 'Rule', exact: true }).fill('The roof is low.');
  await box.getByLabel('Counts for').selectOption({ label: 'only the vehicle of “Sample car”' });
  await box.getByRole('button', { name: 'Save rule' }).click();
  await expect(box.getByRole('listitem').filter({ hasText: 'The roof is low.' })).toContainText('Counts for only the vehicle of project “Sample car”.');
});

/**
 * Stores a finished build of invented boxes, and what a check found in it. A real one takes several minutes.
 * With `again` it stores only a second check of that build, which knows what was accepted.
 * With `lost` the body is missing: the check of the rules did not notice it, or names it.
 */
function store(project: string, revision: number, model: Buffer, again = '', lost: '' | 'unnoticed' | 'named' = ''): string {
  const script = `
import json, sqlite3, sys, uuid
from datetime import UTC, datetime
from pathlib import Path
from ves.buildrules.report import Accepted, CheckedPart, Finding, make_report
from ves.buildrules.rules import public_rules
from ves.buildrules.subject import MissingPart
from ves.rule_store import RuleStore
from ves.service import ArtifactStore, ProjectService
root, project, revision, again, lost = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5]
files = ArtifactStore(root / "artifacts")
vehicle = str(ProjectService(root).get_project(uuid.UUID(project)).vehicle_spec.vehicle_id)
digest = "sha256:" + "0" * 64
parts = [CheckedPart(name=name, role=name, sha256=digest) for name in ("body", "frame")]
found = {
    "S1": [
        Finding(status="not_met", place="door-front-edge", parts=["body"], value=5.25, limit=3.5, unit="mm", at_mm=(500, 800, 700)),
        Finding(status="met", place="door-rear-edge", parts=["body"], value=3.1, limit=3.5, unit="mm", at_mm=(-500, 800, 700)),
        Finding(status="not_checked", place="door-top-edge", parts=["body"], value=0.4, limit=3.5, unit="mm", reason="The edge runs over a curved skin"),
    ],
    "S2": [Finding(status="not_checked", reason="The build states no seam")],
    "S6": [Finding(status="met", parts=["body"])],
}
if again:
    found["S1"].pop()  # Now every place could be checked.
missing = []
if lost:
    parts = parts[1:]
    found = {
        "S1": [Finding(status="not_checked", reason="The build states no seam")],
        "S4": [Finding(status="not_met", parts=["frame"], value=1.6, limit=2.0, worse="lower", unit="mm", at_mm=(500, 400, 250))],
        "S5": [Finding(status="met", parts=["frame"])],
        "S6": [Finding(status="met", parts=["frame"])],
    }
if lost == "named":
    missing = [MissingPart(name="body", role="body", reason="Its surface crosses itself")]
    found["S6"] = [Finding(status="not_met", parts=["body"], reason="It was planned but is not in the build: Its surface crosses itself")]
accepted = RuleStore(ProjectService(root)).deviations(uuid.UUID(project)).deviations
report = make_report(vehicle, parts, public_rules(), found, accepted, missing)
build, check = again or str(uuid.uuid4()), str(uuid.uuid4())
def job(id, kind, params, report, artifacts):
    row = dict(
        id=id, project_id=project, key=id, request="{}", job_type=kind, params=json.dumps(params), inputs="[]",
        base_revision=revision, status="succeeded", attempts=1, max_attempts=1, timeout_s=60, next_run=0,
        created_at=datetime.now(UTC).isoformat(), report=json.dumps(report),
        artifacts=json.dumps([{"name": n, "artifact_id": a.artifact_id, "size_bytes": a.size_bytes} for n, a in artifacts]),
    )
    with db:
        db.execute(f"INSERT INTO jobs ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
db = sqlite3.connect(root / "projects.sqlite", timeout=20)
shown = [dict(name=n, title=n.title(), built=True, files={}, result="pass", checks=[], depth_source=None) for n in ("body", "frame")]
if lost:
    shown[0] |= dict(built=False, result="fail", message="Its surface crosses itself near the front wheel arch")
if not again:
    job(build, "vehicle-build", {}, dict(result="fail" if lost else "pass", parts=shown, checks=[], left_out=[], views=[], files={"glb": "vehicle.glb"}),
        [("vehicle.glb", files.put(sys.stdin.buffer.read()))])
job(check, "build-rules-check", {"build_job_id": build},
    dict(build_job_id=build, build_revision=revision, vehicle=vehicle, counts=report.counts(), unreadable=[]),
    [("rule-report.json", files.put(report.model_dump_json().encode()))])
db.close()
print(build)
`;
  return String(execFileSync(python, ['-c', script, data(), project, String(revision), again, lost], { cwd: repo, input: model })).trim();
}

test('a report puts what is not met first, shows its place, and a person accepts it', async ({ page }) => {
  await sample(page);
  const project = page.url().split('/').pop()!;
  const at = { translation_mm: [0, 0, 0] as [number, number, number], rotation_xyzw: [0, 0, 0, 1] as [number, number, number, number] };
  const box = (name: string, low: number[], high: number[]) => ({ instance_id: name, parent_id: null, transform: at, name, low, high });
  const model = Buffer.from(glb([box('body', [-2000, -800, 300], [2200, 800, 1400]), box('frame', [-1900, -500, 200], [2000, 500, 300])]));
  const build = store(project, 8, model);

  await page.getByRole('tab', { name: 'Build' }).click();
  const report = page.getByRole('region', { name: 'Build rules' });
  await expect(report.getByRole('region').first()).toHaveAccessibleName('Not met');
  const broken = report.getByRole('region', { name: 'Not met', exact: true });
  await expect(broken.getByRole('heading')).toHaveText('Not met (1)');
  await expect(broken).toContainText('Not met. Door front edge, body. 1.75 mm too much. Measured: 5.25 mm, limit: 3.5 mm. At 500, 800, 700 mm.');
  await expect(broken).toContainText('Not checked. Door top edge, body. Measured: 0.4 mm, limit: 3.5 mm. The edge runs over a curved skin.');
  await expect(broken).toContainText('Met. Door rear edge, body. Measured: 3.1 mm, limit: 3.5 mm.');
  await broken.locator('summary').click();
  await expect(broken.locator('.why').last()).toHaveText('Not met: 1. Not checked: 1. The edge runs over a curved skin.');
  await broken.locator('summary').click();
  await expect(report).not.toContainText('0 places measured'); // Nobody planned any for these rules.
  // The reason is there without opening the rule.
  const unknown = report.getByRole('region', { name: 'Not checked' });
  await expect(unknown.getByRole('listitem').first().locator('.why')).toHaveText(/^Not checked\. ./);
  await expect(unknown.getByRole('listitem').filter({ hasText: /S2(?!\d)/ })).toContainText('The app does not know yet where this is on the car.');
  await expect(unknown).not.toContainText('The build states no');
  await expect(report.getByRole('region', { name: 'Met', exact: true }).getByRole('heading')).toHaveText('Met (1)');
  await expect(report.getByRole('button', { name: 'Check again' })).toBeEnabled();

  await expect(broken.getByRole('button', { name: /^Show the place/ })).toHaveCount(0); // Not before the view has this build.
  await page.getByRole('tabpanel').getByRole('button', { name: 'Show in view' }).click();
  await broken.getByRole('button', { name: 'Show the place 1 of rule S1' }).click();
  await expect(broken.getByRole('button', { name: 'Remove the mark' })).toBeVisible();

  await broken.getByRole('button', { name: 'Accept for this vehicle at place 1 of rule S1' }).click();
  await broken.getByLabel('Why is it fine for this vehicle?').fill('A test panel');
  let lost = true;
  await page.route('**/deviations', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    if (!lost) return route.continue();
    lost = false;
    await route.fetch();
    await route.abort();
  });
  await broken.getByRole('button', { name: 'Accept', exact: true }).click();
  await expect(broken.getByRole('alert')).toContainText('No answer arrived.');
  await broken.getByRole('button', { name: 'Check again' }).click();
  await expect(broken).toContainText('Accepted: A test panel. The next check counts it.');
  const list = report.getByRole('region', { name: 'Accepted for this vehicle' });
  await expect(list.getByRole('listitem')).toHaveCount(1);
  await expect(list).toContainText('Rule S1. Door front edge, body. Measured: 5.25. Reason: A test panel.');

  // The next check counts it. Once it is withdrawn, the rule is not met again without another check.
  store(project, 8, model, build);
  await page.route('**/build-rules/S2?*', (route) => route.abort());
  await page.reload();
  await page.getByRole('tab', { name: 'Build' }).click();
  // Places that could not be read are read again on request.
  const lostRule = unknown.getByRole('listitem').filter({ hasText: /S2(?!\d)/ }).first();
  await lostRule.locator('summary').click();
  await expect(lostRule.getByRole('alert')).toContainText('The places could not be read.');
  await page.unroute('**/build-rules/S2?*');
  await lostRule.getByRole('button', { name: 'Try again' }).click();
  await expect(lostRule).toContainText('The app does not know yet where this is on the car.');

  const fine = report.getByRole('region', { name: 'Not met, but accepted' });
  await expect(fine.getByRole('heading')).toHaveText('Not met, but accepted (1)');
  await expect(broken).toHaveCount(0);
  await list.getByRole('button', { name: 'Withdraw for rule S1' }).click();
  await expect(list).toHaveCount(0);
  await expect(fine).toHaveCount(0);
  await expect(broken.getByRole('heading')).toHaveText('Not met (1)');
  await expect(broken).toContainText('It was accepted when this was checked, but is no longer.');
  await expect(broken.getByRole('button', { name: 'Accept for this vehicle at place 1 of rule S1' })).toBeVisible();
});

test('a rule whose places were not all measured is never shown as good, and the open places have names', async ({ page }) => {
  // The service does not send the places yet, so they are added here in the agreed form.
  const seams = { measured: ['door-front-edge'], partly: ['door-top-edge'], not_measured: ['front-door-left', 'front-door-right'] };
  let known = true;
  await page.route(/\/build-rules$/, async (route) => {
    if (!route.request().url().includes('/jobs/')) return route.continue();
    const answer = await route.fetch();
    const report = await answer.json();
    if (!known) return route.fulfill({ response: answer });
    report.places = seams;
    report.open_places = [
      { name: 'door-top-edge', kind: 'seam', parts: ['body'], reason: 'The edge runs over a curved skin' },
      { name: 'front-door-left', kind: 'seam', parts: ['door-1'], reason: 'The part was not built' },
      { name: 'front-door-right', kind: 'seam', parts: [], reason: 'The build states no seam' },
    ];
    report.missing = [{ name: 'door-1', role: 'front-door', reason: 'Its solid was not valid' }];
    report.parts = [{ name: 'body', role: 'body-shell' }];
    for (const rule of report.rules) {
      rule.places = rule.rule_id === 'S2' ? seams : null;
      rule.replaces = rule.rule_id === 'S2' ? { rule_id: 'S9', version: 1 } : null;
      rule.reasons = rule.status === 'not_checked' ? ['The build states no seam'] : [];
    }
    return route.fulfill({ response: answer, json: report });
  });
  await page.goto(HOME);
  // The start page offers the sample car only until there is a project, which the test above makes.
  await page.getByRole('button', { name: 'Open a sample car' }).or(page.getByRole('button', { name: /^Sample car/ })).first().click();
  await expect(page.getByTestId('revision')).toHaveText('Revision 8');
  const project = page.url().split('/').pop()!;
  const at = { translation_mm: [0, 0, 0] as [number, number, number], rotation_xyzw: [0, 0, 0, 1] as [number, number, number, number] };
  store(project, 8, Buffer.from(glb([{ instance_id: 'body', parent_id: null, transform: at, name: 'body', low: [-2000, -800, 300], high: [2200, 800, 1400] }])));
  await page.getByRole('tab', { name: 'Build' }).click();
  const report = page.getByRole('region', { name: 'Build rules' });
  await expect(report).toContainText('Not all places were measured: 3 of 4 are open.');
  await expect(report.getByRole('region').first()).toHaveAccessibleName('Parts that were not built');
  await expect(report.getByRole('region').first()).toContainText('Front door is missing. Its solid was not valid.');
  const partly = report.getByRole('region', { name: 'Only partly checked' });
  await expect(partly.getByRole('heading')).toHaveText('Only partly checked (1)');
  await expect(partly).toContainText('S2, instead of rule S9');
  await expect(partly).toContainText('1 place measured, 1 only partly, 2 not.');
  await expect(partly).toContainText('Not fully checked, because this part is missing: Front door.');
  await expect(partly).toContainText('Not all checked. The app does not know yet where this is on the car.');
  await expect(report.getByRole('region', { name: 'Not checked' }).getByRole('listitem').filter({ hasText: /S2(?!\d)/ })).toHaveCount(0);
  const open = report.getByRole('region', { name: 'Places still to measure' });
  await open.getByText('Places still to measure (3)').click();
  await expect(open.getByRole('listitem')).toHaveText([
    'Body shell. Only partly measured. The edge runs over a curved skin. Door top edge.',
    'Front door. Not measured. The part was not built. Front door left.',
    'Front door right. Not measured. The app does not know yet where this is on the car.',
  ]);
  known = false;
  await page.reload();
  await page.getByRole('tab', { name: 'Build' }).click();
  await expect(report).toContainText('This report does not say how many places were measured, or whether a planned part was not built.');
});

test('a build that lost its body never looks better for it', async ({ page }) => {
  await sample(page);
  const project = page.url().split('/').pop()!;
  const at = { translation_mm: [0, 0, 0] as [number, number, number], rotation_xyzw: [0, 0, 0, 1] as [number, number, number, number] };
  const model = Buffer.from(glb([{ instance_id: 'frame', parent_id: null, transform: at, name: 'frame', low: [-1900, -500, 200], high: [2000, 500, 300] }]));
  const build = store(project, 8, model, '', 'unnoticed');
  await page.getByRole('tab', { name: 'Build' }).click();
  const panel = page.getByRole('tabpanel');
  await expect(panel).toContainText('Not complete: Body is missing.');
  const missing = panel.getByRole('region', { name: 'Missing parts' });
  await expect(missing.getByRole('list').first().getByRole('listitem')).toHaveText(['Body: Its surface crosses itself near the front wheel arch.']);
  await expect(missing).toContainText(/Because of this, \d+ build rules were not checked, or not fully\. They do not count as met:/);
  const names = missing.getByRole('list', { name: 'Rules that were not checked' });
  await expect(names.getByRole('listitem').filter({ hasText: /^Every part is one valid, closed solid \(S6\)$/ })).toHaveCount(1);
  await expect(names.getByRole('listitem').filter({ hasText: /^Seams are 3 mm, .* \(S1\)$/ })).toHaveCount(1);
  await expect(page.getByTestId('finding-counts')).toHaveText(/^Project:\s+0 errors/); // Not a word about the build.
  const report = page.getByRole('region', { name: 'Build rules' });
  const top = report.getByRole('region').first();
  await expect(top).toHaveAccessibleName('Parts that were not built');
  await expect(top).toContainText('Body is missing. Its surface crosses itself near the front wheel arch.');
  // The check of the rules saw only the frame and called two rules met. Neither may stand there as met.
  const held = report.getByRole('region', { name: 'Not checked, because a part is missing' });
  const line = (rule: string) => held.getByRole('listitem').filter({ hasText: new RegExp(`${rule}(?!\\d)`) });
  await expect(line('S6')).toContainText('Not checked, because this part is missing: Body. What was built meets it.');
  await expect(line('S1')).toContainText('Not checked, because this part is missing: Body.');
  await expect(report.getByRole('region', { name: 'Met', exact: true })).toHaveCount(0);
  await expect(report.getByRole('region', { name: 'Not met', exact: true }).getByRole('heading')).toHaveText('Not met (1)');
  // Rules that nobody can measure do not wait for the body.
  await expect(report.getByRole('region', { name: 'Not checked', exact: true }).getByRole('listitem').filter({ hasText: 'When sources disagree' })).toHaveCount(1);

  store(project, 8, model, build, 'named');
  await page.reload();
  await page.getByRole('tab', { name: 'Build' }).click();
  await expect(top).toContainText('Body is missing. Its surface crosses itself.');
  await expect(report.getByRole('region', { name: 'Not met', exact: true }).getByRole('heading')).toHaveText('Not met (2)');
  await expect(line('S5')).toContainText('What was built meets it.');
  await expect(line('S6')).toHaveCount(0);
});

test('a note that an AI client adds through the service is closed by the person', async ({ page }) => {
  await sample(page);
  const at = { translation_mm: [0, 0, 0] as [number, number, number], rotation_xyzw: [0, 0, 0, 1] as [number, number, number, number] };
  const model = Buffer.from(glb([{ instance_id: 'body', parent_id: null, transform: at, name: 'body', low: [-2000, -800, 300], high: [2200, 800, 1400] }]));
  const build = store(page.url().split('/').pop()!, 8, model);
  const note = (title: string) => {
    const script = `
import sys, uuid
from pathlib import Path
from ves.concern_store import ConcernStore
from ves.contracts import AddConcern
from ves.jobs import JobService
from ves.service import ProjectService
store = ConcernStore(JobService(ProjectService(Path(sys.argv[1]))))
wish = AddConcern(kind="design", title=sys.argv[3], part="body", unclear="It looks thin.", box_mm=(0, -800, 300, 400, 800, 1400), idempotency_key=str(uuid.uuid4()))
store.add(uuid.UUID(sys.argv[2]), wish)
`;
    execFileSync(python, ['-c', script, data(), build, title], { cwd: repo });
  };
  note('Thin pillar');
  await page.reload();
  await page.getByRole('tab', { name: 'Build' }).click();
  const ai = page.getByRole('region', { name: 'Noted by an AI' });
  await expect(ai).toContainText('Thin pillar');
  note('Sharp corner');
  await expect(ai.getByRole('heading')).toHaveText('Noted by an AI (2)', { timeout: 10_000 });
  await ai.getByRole('button', { name: 'Close the note: Thin pillar' }).click();
  await ai.getByLabel(/^Why/).fill('It is a sketch');
  await ai.getByRole('button', { name: 'Close it' }).click();
  await expect(ai.getByRole('heading')).toHaveText('Noted by an AI (1)');
  await ai.getByText('Closed (1)').click();
  await expect(ai).toContainText('Thin pillar. It is a sketch. Closed ');
});
