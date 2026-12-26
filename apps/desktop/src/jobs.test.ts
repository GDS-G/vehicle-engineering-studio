import type { Rule } from './contracts.gen';
import { asSentence, filesOf, heldBackBy, lostParts, named, progressOf, readReport, resultOf, verdict } from './useBuild';
import { describe, expect, it, test } from 'vitest';
import { jobBody, type JobData } from './api';
import { longerLimit, readRecipe } from './useJobs';

const recipe = '{"schema_version": "ves.cad.recipe.v1", "slug": "box", "purpose": "synthetic_test", "size": 10.0}';

test('a recipe is sent exactly as it was written', async () => {
  const read = await readRecipe(new File([`\ufeff${recipe}\n`], 'box.json'));
  expect(read).toMatchObject({ slug: 'box', revision: 1, purpose: 'synthetic_test', text: recipe });
  const body = jobBody('p', 4, 'cad-recipe', `{"recipe":${read.text}}`, 600);
  expect(body).toContain('"size": 10.0}');
  expect(JSON.parse(body)).toMatchObject({
    ...{ project_id: 'p', base_revision: 4, job_type: 'cad-recipe', timeout_s: 600 },
    params: { recipe: { size: 10 } },
  });
});

test('a file that is not a recipe is refused with a reason', async () => {
  await expect(readRecipe(new File(['{'], 'a.json'))).rejects.toThrow('a.json is not a JSON file.');
  for (const text of ['null', '[]', '{}', '{"schema_version": 1}']) {
    await expect(readRecipe(new File([text], 'b.json'))).rejects.toThrow('b.json is not a VES CAD recipe.');
  }
  const large = new File([' '.repeat(1024 * 1024 + 1)], 'c.json');
  await expect(readRecipe(large)).rejects.toThrow('over 1 MiB');
});

test('only a job stopped by its time limit is offered a longer one, up to an hour', () => {
  const job = (timeout_s: number, code = 'timeout', job_type = 'cad-recipe', status = 'failed') =>
    longerLimit({ timeout_s, job_type, status, error: { code, message: '' } } as JobData);
  expect([1, 45, 120, 600, 2400, 3599, 3600].map((s) => job(s))).toEqual([1, 2, 4, 20, 60, 60, null]);
  expect(job(600, 'worker_crashed')).toBeNull();
  expect(job(600, 'timeout', 'mock')).toBeNull();
  expect(job(600, 'timeout', 'cad-recipe', 'queued')).toBeNull();
});

describe('the report of a build', () => {
  it('names the rules that a build did not follow', () => {
    const given = [{ rule_id: 'B8', version: 1, reason: 'No ribs yet' }, { rule_id: 'B9' }, { reason: 'No rule' }, null];
    const read = (report: object) => readReport(report).rules;
    expect(read({ rules_used: [{ rule_id: 'S1', version: 2 }, {}], rules_not_followed: given, rules_unreadable: ['L3'], rules_not_listed: 4 })).toEqual({
      used: [{ rule: 'S1', version: 2, reason: null }],
      notFollowed: [{ rule: 'B8', version: 1, reason: 'No ribs yet' }, { rule: 'B9', version: null, reason: null }],
      damaged: 1,
      notShown: 7,
    });
    // An older build says nothing about rules. That is not the same as having followed none.
    expect(read({})).toEqual({ used: null, notFollowed: null, damaged: 0, notShown: 0 });
    expect(read({ rules_used: [], rules_not_followed: [] })).toEqual({ used: [], notFollowed: [], damaged: 0, notShown: 0 });
  });
  const job = (checks?: string, names: string[] = []) =>
    ({ checks, artifacts: names.map((name) => ({ name })) }) as unknown as JobData;

  const fine = { check: 'c', result: 'pass' };
  const part = { name: 'a', built: true, result: 'pass', checks: [fine] };
  const good = { result: 'pass', parts: [part], checks: [fine] };
  const result = (report: unknown, checks = 'pass') => verdict(job(checks), readReport(report)).result;

  it('says passed only when everything did', () => {
    expect(verdict(job('pass'), readReport(good))).toEqual({ result: 'pass', words: 'Built, and its checks passed.' });
    expect(result({ ...good, parts: [{ ...part, checks: [] }] })).toBe('pass');
    expect(result(good, 'incomplete')).toBe('incomplete');
    expect(verdict(job(), readReport(good)).result).toBeNull();
    const unsure: Record<string, unknown> = {
      'no report': null,
      'a text': 'x',
      'no result': { ...good, result: undefined },
      'no parts': { ...good, parts: [] },
      'an object for the parts': { ...good, parts: { a: part } },
      'an unreadable part': { ...good, parts: [part, null] },
      'a part without a result': { ...good, parts: [{ ...part, result: undefined }] },
      'an incomplete part': { ...good, parts: [{ ...part, result: 'incomplete' }] },
      'a part that may not be built': { ...good, parts: [{ ...part, built: 'yes' }] },
      'a check not measured': { ...good, checks: [{ check: 'c', result: 'not_measured' }] },
      'an unknown result': { ...good, checks: [{ check: 'c', result: 'error' }] },
      'an unknown result in a part': { ...good, parts: [{ ...part, checks: [{ check: 'c' }] }] },
      'an unreadable check': { ...good, checks: [null] },
      'an object for the checks': { ...good, checks: {} },
      'something left out': { ...good, left_out: [{}] },
      'something missing': { ...good, missing: [{ sentence: 'a' }] },
    };
    for (const [name, report] of Object.entries(unsure)) expect([name, result(report)]).toEqual([name, 'incomplete']);
  });

  it('shows a failure wherever the report has one', () => {
    const failed: Record<string, unknown> = {
      'the report': { ...good, result: 'fail' },
      'a nameless check': { ...good, checks: [{ result: 'fail' }] },
      'a part': { ...good, parts: [{ ...part, result: 'fail' }] },
      'a check of a part': { ...good, parts: [{ ...part, checks: [{ result: 'fail' }] }] },
      'a part that was not built': { ...good, parts: [part, { built: false }] },
    };
    for (const [name, report] of Object.entries(failed)) expect([name, result(report)]).toEqual([name, 'fail']);
    expect(verdict(job('pass'), readReport({ checks: [{ sentence: 'a', result: 'fail' }] })).words).toBe('Built, 1 check failed.');
    expect(verdict(job('pass'), readReport({ parts: [{ ...part, result: 'fail' }, { built: false }] })).words).toBe(
      'Not complete: Part 2, without a name is missing. In the rest, 1 part failed.',
    );
    // The failed check of a missing part is no fault of the rest.
    const lost = { name: 'body', title: 'Body', built: false, checks: [{ sentence: 'The body is missing', result: 'fail' }] };
    expect(verdict(job('pass'), readReport({ parts: [part, lost] })).words).toBe('Not complete: Body is missing.');
    expect(named(['A', 'B', 'C', 'D'])).toBe('A, B and 2 more parts');
    expect(verdict(job('fail'), readReport(good)).words).toBe('Built, but a check failed.');
  });

  it('never lets a rule look met because a part is missing', () => {
    const report = readReport({ parts: [part, { name: 'body', title: 'Body', built: false, message: 'It crosses itself' }] });
    const check = { kind: 'valid_solid' };
    const rule = (more: object = {}) => ({ rule_id: 'S', version: 1, text: '', check, ...more }) as unknown as Rule;
    const names = (status: 'met' | 'not_checked', of: Rule | null, lost = lostParts(report, [])) => heldBackBy(lost, { status, version: 1 }, of).map((p) => p.name);
    expect(lostParts(report, [])).toEqual([{ name: 'body', title: 'Body', role: null, reason: 'It crosses itself' }]);
    expect([asSentence('its surfaces cross'), asSentence(null)]).toEqual(['Its surfaces cross.', 'The build gives no reason.']);
    expect(names('met', rule())).toEqual(['body']);
    expect(names('not_checked', rule({ parts: ['body'] }))).toEqual(['body']);
    expect(names('not_checked', rule({ parts: ['frame'] }))).toEqual([]);
    expect(names('not_checked', rule({ check: null }))).toEqual([]);
    // A rule that is not known here, or in another version, is only doubtful if it looks met.
    expect([names('met', null), names('met', rule({ version: 2 })), names('not_checked', null)]).toEqual([['body'], ['body'], []]);
    // The check of the rules knows the role, so a rule for other parts still counts.
    const known = lostParts(report, [{ name: 'body', role: 'body', reason: 'Its solid was not valid' }, { name: 'door-1', role: 'front-door', reason: 'x' }]);
    expect(known.map((p) => [p.title, p.reason])).toEqual([['Body', 'Its solid was not valid'], ['Front door', 'x']]);
    expect(names('met', rule({ parts: ['frame'] }), known)).toEqual([]);
    expect(names('met', rule({ parts: ['front-door'] }), known)).toEqual(['door-1']);
    expect(names('met', rule({ check: { kind: 'joint_width', between: [['frame'], ['body']] } }), known)).toEqual(['body']);
    expect(names('met', rule(), [])).toEqual([]);
  });

  it('takes the checks of a part from the whole list when the part only counts them', () => {
    // As the generator writes it: each part has a number, and every check stands in the list of the report.
    const checks = [
      { sentence: 'No tunnel', part: 'b', result: 'not_measured' },
      { sentence: 'Length', part: 'a', result: 'pass' },
      { sentence: 'No overlap', part: null, result: 'pass' },
      { sentence: 'Of another part', part: 'z', result: 'pass' },
    ];
    const report = readReport({ result: 'incomplete', parts: [{ ...part, checks: 1 }, { ...part, name: 'b', result: 'incomplete', checks: 1 }], checks });
    expect(report.parts.map((p) => [p.checks.map((c) => c.sentence), resultOf(p)])).toEqual([
      [['Length'], 'pass'],
      [['No tunnel'], 'incomplete'],
    ]);
    expect(report.checks.map((c) => c.sentence)).toEqual(['No overlap', 'Of another part']);
    const cut = readReport({ parts: [{ ...part, checks: 5 }, { ...part, name: 'b', checks: 1 }], checks, shortened: { checks: 6 } });
    expect(cut.parts.map((p) => p.more)).toEqual([4, 0]);
    expect(report.parts.map((p) => p.more)).toEqual([0, 0]);
    const failed = readReport({ ...good, parts: [{ ...part, checks: 1 }], checks: [{ sentence: 'x', part: 'a', result: 'fail' }] });
    expect(verdict(job('pass'), failed).words).toBe('Built, 1 check failed.');
  });

  it('says once what counts for several parts, and how much a shortened list leaves out', () => {
    const same = { sentence: 'Roof width assumed' };
    const report = readReport({
      ...{ assumptions: [{ ...same, part: 'frame' }, { ...same, part: 'body' }, { ...same, part: 'body' }] },
      ...{ missing: [{ sentence: 'a', part: 'x' }], left_out: [{ sentence: 'a', part: 'x' }, { sentence: 'b', part: 'x' }] },
      ...{ concerns: [{ title: 't' }], shortened: { concerns: 2, checks: 0, changed: 'x' } },
    });
    expect(report.lists.assumptions.map((i) => i.part)).toEqual(['frame, body']);
    expect(report.lists.left_out.map((i) => i.sentence)).toEqual(['b']);
    expect(report.shortened).toEqual({ concerns: 2 });
    expect(verdict(job('pass'), report).words).toContain('3 ');
  });

  it('counts concerns, reads what it can of them, and still says passed', () => {
    const box_mm = [0, 0, 0, 100, 50, 20];
    const full = {
      ...{ id: '1', kind: 'design', title: 'Tyre touches the arch', part: 'a', field: 'tyre_width_mm', view: 'side', box_mm },
      ...{ unclear: 'u', assumed: 'b', settle: 'c', value: { amount: 12.345, unit: 'mm' }, picture: { sha256: 'sha256:x', box_px: [10, 20, 30, 40] } },
    };
    const bad = [{ picture: { box_px: [9, 0, 1, 2] } }, 'x', { kind: 'new', box_mm: [1, 2, 3, 0, 5, 6], view: 'top', value: { amount: 'much' } }, { box_mm: [1, 2, null, 4, 5, 6] }];
    const report = readReport({ ...good, concerns: [full, ...bad] });
    expect(verdict(job('pass'), report)).toEqual({ result: 'pass', words: 'Built, and its checks passed. 5 quality concerns.' });
    expect(report.concerns[0]).toMatchObject({ kind: 'design', value: '12.35 mm', box: box_mm, view: 'side', sha256: 'sha256:x', pixels: [10, 20, 30, 40] });
    for (const c of report.concerns.slice(1)) expect(c).toMatchObject({ kind: 'unclear', box: null, view: null, value: null, pixels: null });
    expect(new Set(report.concerns.map((c) => c.id)).size).toBe(5);
    expect(report.concerns[2].title).toBe('x');
  });

  it('takes a part with a file as built when the report does not say', () => {
    const parts = [{ name: 'a', files: { step: 'a.step' } }, { files: { step: null } }, { name: 'c', built: false, files: { step: 'c.step' } }];
    expect(readReport({ parts }).parts.map((p) => [p.title, p.built])).toEqual([['a', true], ['Part 2, without a name', null], ['c', false]]);
  });

  it('names the step of a running build, whatever the service leaves out', () => {
    const words = (progress?: unknown) => progressOf({ progress } as unknown as JobData);
    expect(words({ done: 1, total: 4, step: 'Building the body' })).toBe('Building the body, 1 of 4 steps done');
    expect(words({ done: 0, total: 0, step: 'Planning' })).toBe('Planning');
    expect([words(), words(null), words({ step: 5 })]).toEqual(['Building', 'Building', 'Building']);
  });

  it('puts the CAD file of the whole vehicle first, and keeps files it does not know', () => {
    const report = readReport({ parts: [{ name: 'b', title: 'Body', files: { step: 'b.step' } }] });
    const files = filesOf(job('pass', ['x.bin', 'b.step', 'vehicle.glb', 'assembly.step']), report);
    expect(files.map((f) => f.name)).toEqual(['assembly.step', 'vehicle.glb', 'b.step', 'x.bin']);
  });
});
