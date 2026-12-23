import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { expect, it } from 'vitest';

const repo = path.resolve(import.meta.dirname, '../../..');
const python =
  process.env.VES_PYTHON ??
  path.join(repo, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');

// Runs serve.py as usual, but prints every thread's stack if the API is still up after 15 seconds.
const TRACED = [
  'import faulthandler, runpy, sys',
  'faulthandler.dump_traceback_later(15)',
  'sys.argv = sys.argv[1:]',
  "runpy.run_path(sys.argv[0], run_name='__main__')",
].join('; ');

it('starts the API and stops it when the parent closes the pipe', { timeout: 45_000 }, async () => {
  const data = mkdtempSync(path.join(tmpdir(), 'ves-sidecar-'));
  const child = spawn(
    python,
    ['-c', TRACED, path.join(import.meta.dirname, 'serve.py'), '--data-dir', data, 'serve', '--port', '0'],
    { env: { ...process.env, VES_API_TOKEN: 'x'.repeat(32) }, stdio: ['pipe', 'ignore', 'pipe'] },
  );
  const exited = once(child, 'exit');
  let log = '';
  child.stderr.on('data', (chunk) => (log += chunk));
  const within = async <T>(what: string, wanted: Promise<T>) => {
    let timer: NodeJS.Timeout;
    const late = new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new Error(`The API ${what} in 20 seconds. Its log:\n${log}`)), 20_000);
    });
    return Promise.race([wanted, late]).finally(() => clearTimeout(timer));
  };
  try {
    const ready = new Promise<string>((resolve) => {
      child.stderr.on('data', () => {
        const found = /running on (http:\/\/127\.0\.0\.1:\d+)/.exec(log);
        if (found) resolve(found[1]);
      });
    });
    const url = await within('did not start', ready);
    expect((await fetch(`${url}/v1/capabilities`)).status).toBe(403);
    child.stdin.end();
    expect((await within('did not stop', exited))[0]).toBe(0);
  } finally {
    child.kill();
    rmSync(data, { recursive: true, force: true, maxRetries: 5 });
  }
});
