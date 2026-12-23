// Drives the built desktop app through WebDriver: create a project, load the sample, move a part and
// close the window. Then open the project again, kill the app, and check both times that the API stops.
// Linux and Windows. See docs/runbooks/desktop.md.
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

const windows = process.platform === 'win32';
const app = path.resolve(import.meta.dirname, '..');
const application = path.join(app, 'src-tauri', 'target', 'debug', `ves-desktop${windows ? '.exe' : ''}`);
const out = path.resolve(app, '../../Build/desktop-native');
mkdirSync(out, { recursive: true });
const data = mkdtempSync(path.join(out, 'data-'));
const driver = spawn('tauri-driver', [], {
  env: { ...process.env, VES_DATA_DIR: data },
  stdio: ['ignore', 'ignore', 'inherit'],
});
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

async function start() {
  const { sessionId } = await call('POST', '/session', {
    capabilities: { alwaysMatch: { 'tauri:options': { application } } },
  });
  const s = `/session/${sessionId}`;
  const find = (xpath) =>
    until(xpath, async () => {
      const found = await call('POST', `${s}/element`, { using: 'xpath', value: xpath });
      return `${s}/element/${Object.values(found)[0]}`;
    });
  const text = async (xpath) => call('GET', `${await find(xpath)}/text`);
  return {
    s,
    find,
    text,
    click: async (xpath) => call('POST', `${await find(xpath)}/click`, {}),
    type: async (xpath, keys) => call('POST', `${await find(xpath)}/value`, { text: keys }),
    script: (script) => call('POST', `${s}/execute/sync`, { script, args: [] }),
    notice: (words) =>
      until(words, async () => (await text('//*[@data-testid="notice"]')).includes(words)),
  };
}
async function stops(how, stop) {
  assert.ok(processes(data).length > 0, 'the API is running');
  await stop();
  await until('the app to stop', () => processes(application).length === 0);
  await until('the API to stop', () => processes(data).length === 0);
  console.log(`The API stopped when the app was ${how}.`);
}

try {
  await until('tauri-driver', () => call('GET', '/status'));
  let window = await start();
  await window.type('//*[@id="project-name"]', 'Native window');
  await window.click('//button[.="Create project"]');
  await window.click('//button[.="Load synthetic sample"]');
  await window.notice('Loaded the synthetic sample');
  await window.click('//*[@role="treeitem"][starts-with(@aria-label,"wheel-fl")]');
  const y = '//input[@aria-label="Y position in millimetres"]';
  await window.type(y, '\uE010.5'); // End, then the text.
  await window.type(y, '\uE013'); // Arrow up adds 1.
  await window.click('//button[.="Apply move"]');
  await window.notice('Moved wheel-fl');
  await window.notice('Findings: 1 new');
  const saved = await call('GET', `${await window.find(y)}/property/value`);
  assert.equal(saved, '51.5');
  writeFileSync(path.join(out, 'window.png'), Buffer.from(await call('GET', `${window.s}/screenshot`), 'base64'));
  console.log(await window.text('//*[@data-testid="notice"]'));
  const core = await call('POST', `${window.s}/execute/async`, {
    script: `const done = arguments[0];
      window.__TAURI_INTERNALS__.invoke('plugin:app|version').then(() => done('allowed'), (e) => done(String(e)));`,
    args: [],
  });
  assert.match(core, /not allowed/, 'the window cannot call Tauri core commands');
  const id = await window.script("return JSON.parse(localStorage.getItem('ves.recent-projects'))[0]");

  await stops('closed', () =>
    windows
      ? // Without /F this asks the window to close, as its close button does.
        processes(application).forEach((pid) => execFileSync('taskkill', ['/PID', String(pid)]))
      : call('DELETE', `${window.s}/window`),
  );
  await call('DELETE', window.s).catch(() => {}); // The closed window may already have ended it.

  window = await start();
  await window.type('//*[@id="project-id"]', id);
  await window.click('//button[.="Open project"]');
  await window.click('//*[@role="treeitem"][starts-with(@aria-label,"wheel-fl")]');
  await until('the saved position', async () =>
    (await call('GET', `${await window.find(y)}/property/value`)) === '51.5',
  );
  console.log('Opened the saved project again.');
  await stops('killed', () => processes(application).forEach((pid) => process.kill(pid, 'SIGKILL')));
} finally {
  driver.kill();
}
