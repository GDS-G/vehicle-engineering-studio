// Drives the app built by `npm run native:build`: create a project, load the sample, move a part and
// close the window. Then open the project again, show an exported file, kill the app, and check both times that the API stops.
// Linux uses WebDriver. On Windows, WebView2 ignores the debugging port that WebDriver asks for, because
// Tauri passes its own browser arguments, so Playwright attaches to the port in the test build instead.
// See docs/runbooks/desktop.md.
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { chromium } from '@playwright/test';
import { glb } from '../e2e/glb.ts';

const windows = process.platform === 'win32';
const app = path.resolve(import.meta.dirname, '..');
const application = path.join(app, 'src-tauri/target/window-test/debug', `ves-desktop${windows ? '.exe' : ''}`);
const out = path.resolve(app, '../../Build/desktop-native');
mkdirSync(out, { recursive: true });
const data = mkdtempSync(path.join(out, 'data-'));
// The app saves into the Downloads folder. On Linux this test has its own; on Windows it removes what it saved.
const config = path.join(data, 'config');
const downloads = path.join(data, 'Downloads');
mkdirSync(config);
mkdirSync(downloads);
writeFileSync(path.join(config, 'user-dirs.dirs'), `XDG_DOWNLOAD_DIR="${downloads}"\n`);
const run = (program) =>
  spawn(program, [], {
    env: { ...process.env, VES_DATA_DIR: data, ...(!windows && { XDG_CONFIG_HOME: config }) },
    stdio: ['ignore', 'ignore', 'inherit'],
  });
const driver = windows ? null : run('tauri-driver');
const base = 'http://127.0.0.1:4444';
async function call(method, route, body) {
  const answer = await fetch(base + route, { method, body: body && JSON.stringify(body) });
  const { value } = await answer.json();
  if (value?.error) throw new Error(`${value.error}: ${value.message}`);
  return value;
}
async function until(what, check) {
  let last;
  for (const end = Date.now() + 30_000; Date.now() < end; await sleep(150)) {
    const value = await Promise.resolve().then(check).catch((error) => void (last = error));
    if (value) return value;
  }
  throw new Error(`Timed out waiting for ${what}`, { cause: last });
}
/** IDs of the processes whose command line contains the text. */
function processes(text) {
  if (windows) {
    // The text goes in through the environment, so this PowerShell process does not match itself.
    const script =
      'Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($env:FIND) } | ForEach-Object ProcessId';
    const found = execFileSync('powershell', ['-NoProfile', '-Command', script], {
      encoding: 'utf8',
      env: { ...process.env, FIND: text },
    });
    return found.split(/\s+/).filter(Boolean).map(Number);
  }
  try {
    return execFileSync('pgrep', ['-f', text], { encoding: 'utf8' }).trim().split('\n').map(Number);
  } catch {
    return [];
  }
}

async function attach() {
  run(application);
  const page = await until('the window', async () => {
    const browser = await chromium.connectOverCDP('http://127.0.0.1:9222');
    return browser.contexts()[0].pages()[0];
  });
  page.setDefaultTimeout(30_000);
  const at = (xpath) => page.locator(`xpath=${xpath}`);
  return {
    click: (xpath) => at(xpath).click(),
    text: (xpath) => at(xpath).innerText(),
    value: (xpath) => at(xpath).inputValue(),
    type: (xpath, text) => at(xpath).pressSequentially(text),
    press: (xpath, key) => at(xpath).press(key),
    script: (body) => page.evaluate(`(() => { ${body} })()`),
    screenshot: () => page.screenshot(),
    // Without /F this asks the window to close, as its close button does.
    close: () =>
      processes(application).forEach((pid) => execFileSync('taskkill', ['/PID', String(pid)])),
  };
}
async function startWithWebDriver() {
  await until('tauri-driver', () => call('GET', '/status'));
  const { sessionId } = await call('POST', '/session', {
    capabilities: { alwaysMatch: { 'tauri:options': { application } } },
  });
  const s = `/session/${sessionId}`;
  const find = (xpath) =>
    until(xpath, async () => {
      const found = await call('POST', `${s}/element`, { using: 'xpath', value: xpath });
      return `${s}/element/${Object.values(found)[0]}`;
    });
  const type = async (xpath, text) => call('POST', `${await find(xpath)}/value`, { text });
  return {
    click: async (xpath) => call('POST', `${await find(xpath)}/click`, {}),
    text: async (xpath) => call('GET', `${await find(xpath)}/text`),
    value: async (xpath) => call('GET', `${await find(xpath)}/property/value`),
    type,
    press: (xpath, key) => type(xpath, { End: '\uE010', ArrowUp: '\uE013' }[key]),
    script: (script) => call('POST', `${s}/execute/sync`, { script, args: [] }),
    screenshot: async () => Buffer.from(await call('GET', `${s}/screenshot`), 'base64'),
    close: () => call('DELETE', `${s}/window`),
  };
}
const start = windows ? attach : startWithWebDriver;

/** Blender is not installed here, so store an invented export while the service is stopped. */
function storeExport(project, file) {
  const repo = process.env.VES_REPO ?? path.resolve(app, '../..');
  const python = process.env.VES_PYTHON ?? path.join(repo, windows ? '.venv/Scripts/python.exe' : '.venv/bin/python');
  const script = `
import json, sqlite3, sys, uuid
from pathlib import Path
from ves.service import ArtifactStore
root, project, revision = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
file = ArtifactStore(root / "artifacts").put(sys.stdin.buffer.read())
row = dict(
    id=str(uuid.uuid4()), project_id=project, key="invented", request="{}", job_type="blender-export",
    params="{}", inputs="[]", base_revision=revision, status="succeeded", attempts=1, max_attempts=1,
    timeout_s=60, next_run=0, created_at="2026-01-01T00:00:00+00:00",
    report=json.dumps({"status": "pass", "preliminary_parts": 1}),
    artifacts=json.dumps([{"name": "assembly.glb", "artifact_id": file.artifact_id, "size_bytes": file.size_bytes}]),
)
db = sqlite3.connect(root / "projects.sqlite")
with db:
    db.execute(f"INSERT INTO jobs ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
db.close()
`;
  const args = ['-c', script, data, project.project_id, String(project.revision)];
  execFileSync(python, args, { input: Buffer.from(file), stdio: ['pipe', 'inherit', 'inherit'] });
}
async function stops(how, stop) {
  assert.ok(processes(data).length > 0, 'the API is running');
  await stop();
  await until('the app to stop', () => processes(application).length === 0);
  await until('the API to stop', () => processes(data).length === 0);
  console.log(`The API stopped when the app was ${how}.`);
}

try {
  let window = await start();
  const notice = (words) =>
    until(words, async () => (await window.text('//*[@data-testid="notice"]')).includes(words));
  await window.type('//*[@id="project-name"]', 'Native window');
  await window.click('//button[.="Create project"]');
  await window.click('//button[.="Load synthetic sample"]');
  await notice('Loaded the synthetic sample');
  const wheel = '//*[@role="treeitem"][starts-with(@aria-label,"wheel-fl")]';
  await window.click(wheel);
  const y = '//input[@aria-label="Y position in millimetres"]';
  await window.press(y, 'End');
  await window.type(y, '.5');
  await window.press(y, 'ArrowUp'); // Adds 1.
  await window.click('//button[.="Apply move"]');
  await notice('Moved wheel-fl');
  await notice('Findings: 1 new');
  assert.equal(await window.value(y), '51.5');
  writeFileSync(path.join(out, 'window.png'), await window.screenshot());
  console.log(await window.text('//*[@data-testid="notice"]'));
  const core = await window.script(
    "return window.__TAURI_INTERNALS__.invoke('plugin:app|version').then(() => 'allowed', String)",
  );
  assert.match(core, /not allowed/, 'the window cannot call Tauri core commands');
  const read = async (route) =>
    JSON.parse(
      await window.script(
        `return window.__TAURI_INTERNALS__.invoke('api_request', { method: 'GET', path: '${route}' }).then((a) => a.body)`,
      ),
    );
  const [{ project_id }] = await read('/v1/projects');
  const project = await read(`/v1/projects/${project_id}/snapshot`);
  const refused = await window.script(
    `return window.__TAURI_INTERNALS__.invoke('job_file', { jobId: '${project_id}', name: 'assembly.glb' })
      .then(() => 'allowed', (reason) => reason.status + ' ' + reason.body)`,
  );
  assert.match(refused, /^404 .*not_found/, 'the window gets the reason for a file that does not exist');
  await stops('closed', window.close);

  const { instances, parts } = project.assembly;
  const boxes = instances.flatMap((item) => {
    const { bounds } = parts.find((part) => part.part_id === item.part_id);
    return bounds ? [{ ...item, low: bounds.minimum_mm, high: bounds.maximum_mm }] : [];
  });
  const file = Buffer.from(glb(boxes));
  storeExport(project, file);

  window = await start();
  await window.click('//button[.="Native window"]'); // From the project list.
  await window.click(wheel);
  await until('the saved position', async () => (await window.value(y)) === '51.5');
  console.log('Opened the saved project again.');
  await window.click('//button[@role="tab"][.="Jobs"]');
  await window.click('//button[.="Show in view"]');
  await until('the export', async () =>
    (await window.text('//*[@data-testid="notice"]')).includes(`The view shows the export of revision ${project.revision}`),
  );
  assert.match(await window.text('//*[@aria-label="Export in the view"]'), /PRELIMINARY TEST/);
  writeFileSync(path.join(out, 'export.png'), await window.screenshot());
  console.log('Showed an exported file.');
  await window.click('//summary[starts-with(normalize-space(.),"Save files")]');
  const saved = [];
  for (const _ of [1, 2]) {
    await window.click('//button[normalize-space(.)="Save assembly.glb"]');
    const each = await until('the saved file', async () => {
      const text = await window.text('//*[@data-testid="notice"]');
      return text.startsWith('Saved ') && text.slice(6) !== saved[0] && text.slice(6);
    });
    assert.ok(path.isAbsolute(each), `the window shows the full path, not ${each}`);
    if (!windows) assert.equal(path.dirname(each), downloads);
    assert.ok(readFileSync(each).equals(file), `${each} is the file of the job`);
    saved.push(each);
  }
  // Both are still there, and only files that proved to be this test's own are removed.
  for (const each of saved) assert.ok(readFileSync(each).equals(file), `${each} was not changed`);
  for (const each of saved) rmSync(each);
  console.log('Saved a file twice without overwriting it.');
  await window.click('//button[.="Drawing"]');
  await window.click('//button[.="Left"]');
  await until('the drawing panel', () => window.text('//button[.="Load drawing"]'));
  // An invented picture. The system file dialog itself cannot be driven from here.
  await window.script(`
    const canvas = document.createElement('canvas');
    canvas.width = 400;
    canvas.height = 200;
    canvas.getContext('2d').fillRect(50, 50, 300, 100);
    const bytes = Uint8Array.from(atob(canvas.toDataURL('image/png').split(',')[1]), (c) => c.charCodeAt(0));
    const list = new DataTransfer();
    list.items.add(new File([bytes], 'invented.png', { type: 'image/png' }));
    const input = document.querySelector('input[type=file]');
    input.files = list.files;
    input.dispatchEvent(new Event('change', { bubbles: true }));
  `);
  await until('the drawing', async () =>
    (await window.text('//*[@aria-label="Drawing accuracy"]')).includes('Not to scale yet'),
  );
  writeFileSync(path.join(out, 'drawing.png'), await window.screenshot());
  console.log('Showed a local drawing.');
  await stops('killed', () => processes(application).forEach((pid) => process.kill(pid, 'SIGKILL')));
} finally {
  driver?.kill();
  // Only a failed run still has the app open.
  if (windows) processes(application).forEach((pid) => process.kill(pid, 'SIGKILL'));
}
process.exit(); // Playwright may still hold its connection to the closed window.
