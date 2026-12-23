// Runs the studio in a browser: starts the VES API on a random port with a one-session token,
// then serves the UI and proxies /v1 to it. Usage: npm run studio -- [--preview] [--port N] [--data-dir DIR]
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { createServer, preview } from 'vite';
import { apiUrl } from '../sidecar/ready.mjs';

const app = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const repo = path.resolve(app, '../..');
const { values } = parseArgs({
  options: {
    preview: { type: 'boolean', default: false },
    port: { type: 'string', default: '5173' },
    'data-dir': { type: 'string' }, // Without it the service chooses the folder and says which.
  },
});

const python =
  process.env.VES_PYTHON ??
  path.join(repo, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
if (!existsSync(python)) {
  console.error(`No Python environment at ${python}. Run "uv sync --locked" in ${repo}.`);
  process.exit(1);
}

const token = randomBytes(32).toString('hex');
const folder = values['data-dir'] ? ['--data-dir', path.resolve(values['data-dir'])] : [];
// Port 0 lets the API bind any free port itself, so no other process can take it first.
const sidecar = spawn(
  python,
  [path.join(app, 'sidecar/serve.py'), ...folder, 'serve', '--port', '0'],
  { cwd: repo, env: { ...process.env, VES_API_TOKEN: token, PYTHONIOENCODING: 'utf-8' }, stdio: ['pipe', 'ignore', 'pipe'] },
);
let stopping = false;
function stop(code = 0) {
  stopping = true;
  sidecar.kill();
  process.exit(code);
}
process.on('SIGINT', () => stop());
process.on('SIGTERM', () => stop());
process.on('exit', () => sidecar.kill());

const url = await new Promise((resolve) => {
  const recent = [];
  const slow = setTimeout(() => {
    console.error(`The VES API was not ready after 40 seconds. Its log:\n${recent.join('\n') || '(empty)'}`);
    stop(1);
  }, 40_000);
  createInterface({ input: sidecar.stderr }).on('line', (line) => {
    if (/^VES (note|projects): /.test(line)) console.log(line);
    const found = apiUrl(line);
    if (found) {
      clearTimeout(slow);
      resolve(found);
    }
    recent.push(line);
    if (recent.length > 20) recent.shift();
  });
  sidecar.on('error', (error) => {
    console.error(`The VES API could not start: ${error.message}`);
    process.exit(1);
  });
  sidecar.on('exit', (code) => {
    if (stopping) return;
    console.error(`The VES API stopped (exit ${code}).\n${recent.join('\n')}`);
    process.exit(1);
  });
});

process.env.VES_SIDECAR_URL = url;
process.env.VES_SIDECAR_TOKEN = token;
const options = { root: app, configFile: path.join(app, 'vite.config.ts') };
const port = Number(values.port);
if (values.preview) await preview({ ...options, preview: { port } });
else await (await createServer({ ...options, server: { port } })).listen();
console.log(`VES studio: http://127.0.0.1:${port}  (API ${url})`);
