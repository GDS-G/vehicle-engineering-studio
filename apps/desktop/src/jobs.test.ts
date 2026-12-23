import { expect, test } from 'vitest';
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
