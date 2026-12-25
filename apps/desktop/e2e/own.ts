import { spawn, type ChildProcess } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { expect, test } from './test';

/**
 * A studio of its own for the tests of one file, which then run in turn. The service keeps no drawings or rules below a
 * Git checkout, where the other tests have their data.
 */
export function ownStudio(port: number) {
  const HOME = `http://127.0.0.1:${port}`;
  let folder = '';
  let studio: ChildProcess;
  test.describe.configure({ mode: 'serial' });
  test.beforeAll(async () => {
    folder = mkdtempSync(path.join(tmpdir(), 'ves-own-'));
    studio = spawn(process.execPath, ['scripts/studio.mjs', '--preview', '--port', `${port}`, '--data-dir', folder], {
      cwd: path.resolve(import.meta.dirname, '..'),
      stdio: 'ignore',
    });
    await expect(async () => expect((await fetch(`${HOME}/v1/settings`)).ok).toBe(true)).toPass({ timeout: 45_000 });
  });
  test.afterAll(async () => {
    const ended = new Promise((resolve) => studio.once('exit', resolve));
    studio.kill();
    await ended;
    rmSync(folder, { recursive: true, force: true, maxRetries: 20, retryDelay: 250 });
  });
  return { HOME, data: () => folder };
}
