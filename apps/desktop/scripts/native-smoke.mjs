// Drives the built desktop app through WebDriver: create a project, load the sample, move a part,
// then kill the app and check that its API stops too. Linux only. See docs/runbooks/desktop.md.
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

const app = path.resolve(import.meta.dirname, '..');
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
  for (const end = Date.now() + 30_000; Date.now() < end; await sleep(150)) {
    const value = await Promise.resolve().then(check).catch(() => null);
    if (value) return value;
  }
  throw new Error(`Timed out waiting for ${what}`);
}
const processes = (pattern) => {
  try {
    return execFileSync('pgrep', ['-f', pattern], { encoding: 'utf8' }).trim().split('\n');
  } catch {
    return [];
  }
};

try {
  await until('tauri-driver', () => call('GET', '/status'));
  const application = path.join(app, 'src-tauri/target/debug/ves-desktop');
  const { sessionId } = await call('POST', '/session', {
    capabilities: { alwaysMatch: { 'tauri:options': { application } } },
  });
  const s = `/session/${sessionId}`;
  const find = (xpath) =>
    until(xpath, async () => {
      const found = await call('POST', `${s}/element`, { using: 'xpath', value: xpath });
      return `${s}/element/${Object.values(found)[0]}`;
    });
  const click = async (xpath) => call('POST', `${await find(xpath)}/click`, {});
  const type = async (xpath, text) => call('POST', `${await find(xpath)}/value`, { text });
  const text = async (xpath) => call('GET', `${await find(xpath)}/text`);
  const notice = (words) =>
    until(words, async () => (await text('//*[@data-testid="notice"]')).includes(words));

  await type('//*[@id="project-name"]', 'Native window');
  await click('//button[.="Create project"]');
  await click('//button[.="Load synthetic sample"]');
  await notice('Loaded the synthetic sample');
  await click('//*[@role="treeitem"][starts-with(@aria-label,"wheel-fl")]');
  await type('//input[@aria-label="Y position in millimetres"]', '.5');
  await type('//input[@aria-label="Y position in millimetres"]', '\uE013'); // Arrow up adds 1.
  await click('//button[.="Apply move"]');
  await notice('Moved wheel-fl');
  await notice('Findings: 1 new');
  const saved = await call('GET', `${await find('//input[@aria-label="Y position in millimetres"]')}/property/value`);
  assert.equal(saved, '51.5');
  writeFileSync(path.join(out, 'window.png'), Buffer.from(await call('GET', `${s}/screenshot`), 'base64'));
  console.log(await text('//*[@data-testid="notice"]'));

  const core = await call('POST', `${s}/execute/async`, {
    script: `const done = arguments[0];
      window.__TAURI_INTERNALS__.invoke('plugin:app|version').then(() => done('allowed'), (e) => done(String(e)));`,
    args: [],
  });
  assert.match(core, /not allowed/, 'the window cannot call Tauri core commands');

  assert.equal(processes(`serve.py --data-dir ${data}`).length, 1, 'one API process is running');
  process.kill(Number(processes('target/debug/ves-desktop')[0]), 'SIGKILL');
  await until('the API to stop', () => processes(`serve.py --data-dir ${data}`).length === 0);
  console.log('The API stopped when the app was killed.');
} finally {
  driver.kill();
}
