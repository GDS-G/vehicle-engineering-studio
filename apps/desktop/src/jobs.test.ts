import { filesOf, progressOf, readReport, verdict } from './useBuild';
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
  const job = (checks?: string, names: string[] = []) =>
    ({ checks, artifacts: names.map((name) => ({ name })) }) as unknown as JobData;

  it('survives anything, and never turns it into a passed check', () => {
    for (const value of [null, 5, 'x', [], {}, { parts: 5, checks: {}, views: [null], files: [1] }, { parts: [null, { name: 3 }] }]) {
      const report = readReport(value);
      expect([report.parts, report.checks, report.views, report.files]).toEqual([[], [], [], {}]);
      expect(verdict(job(), report).result).toBeNull();
    }
    const odd = readReport({ parts: [{ name: 'a', built: 'yes', result: 'ok', checks: [{ check: 'c', result: 'ok', measured: 'much' }, {}] }] });
    expect(odd.parts[0]).toMatchObject({ title: 'a', built: false, result: null });
    expect(odd.parts[0].checks).toEqual([{ sentence: 'c', part: null, field: null, result: 'not_measured', numbers: '' }]);
  });

  it('believes a failed check more than the summary', () => {
    const report = readReport({ checks: [{ sentence: 'a', result: 'fail' }] });
    expect(verdict(job('pass'), report)).toEqual({ result: 'fail', words: 'Built, 1 check failed.' });
    expect(verdict(job('fail'), readReport({})).words).toBe('Built, but a check failed.');
    expect(verdict(job('incomplete'), readReport({})).result).toBe('incomplete');
    expect(verdict(job('pass'), readReport({})).result).toBe('pass');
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
