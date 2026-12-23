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

it('starts the API and stops it when the parent closes the pipe', { timeout: 40_000 }, async () => {
  const data = mkdtempSync(path.join(tmpdir(), 'ves-sidecar-'));
  const child = spawn(
    python,
    [path.join(import.meta.dirname, 'serve.py'), '--data-dir', data, 'serve', '--port', '0'],
    { env: { ...process.env, VES_API_TOKEN: 'x'.repeat(32) }, stdio: ['pipe', 'ignore', 'pipe'] },
  );
  const exited = once(child, 'exit');
  try {
    const url = await new Promise<string>((resolve) => {
      let log = '';
      child.stderr.on('data', (chunk) => {
        log += chunk;
        const found = /running on (http:\/\/127\.0\.0\.1:\d+)/.exec(log);
        if (found) resolve(found[1]);
      });
    });
    expect((await fetch(`${url}/v1/capabilities`)).status).toBe(403);
    child.stdin.end();
    expect((await exited)[0]).toBe(0);
  } finally {
    child.kill();
    rmSync(data, { recursive: true, force: true, maxRetries: 5 });
  }
});
