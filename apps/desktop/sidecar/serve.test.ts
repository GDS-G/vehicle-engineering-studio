import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { expect, it } from 'vitest';
import { apiUrl } from './ready.mjs';

const repo = path.resolve(import.meta.dirname, '../../..');
const python =
  process.env.VES_PYTHON ??
  path.join(repo, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');

it('finds the address in plain and coloured logs', () => {
  const line = 'INFO:     Uvicorn running on http://127.0.0.1:50095 (Press CTRL+C to quit)';
  // Logged by CI on Windows.
  const coloured =
    '\x1b[32mINFO\x1b[0m:     Uvicorn running on \x1b[1mhttp://127.0.0.1:50095\x1b[0m (Press CTRL+C to quit)';
  expect(apiUrl(line)).toBe('http://127.0.0.1:50095');
  expect(apiUrl(coloured)).toBe('http://127.0.0.1:50095');
  expect(apiUrl('INFO:     Application startup complete.')).toBeUndefined();
});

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
        const found = apiUrl(log.slice(0, log.lastIndexOf('\n') + 1));
        if (found) resolve(found);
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
