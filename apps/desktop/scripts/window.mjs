// Opens the desktop window for a test and works it like a person: click, type, read, close.
// Linux uses WebDriver. On Windows, Playwright attaches to the debugging port of WebView2, which only a
// test may open: `npm run native:build` sets it in the test build, and the test of the installed app
// sets it from outside. See docs/runbooks/desktop.md.
import { execFileSync, spawn } from 'node:child_process';
import { setTimeout as sleep } from 'node:timers/promises';
import { chromium } from '@playwright/test';

const windows = process.platform === 'win32';
const base = 'http://127.0.0.1:4444';
async function call(method, route, body) {
  const answer = await fetch(base + route, { method, body: body && JSON.stringify(body) });
  const { value } = await answer.json();
  if (value?.error) throw new Error(`${value.error}: ${value.message}`);
  return value;
}
/** Waits until the check gives something. An error with `final` ends the wait at once. */
export async function until(what, check, seconds = 30) {
  let last;
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(150)) {
    const value = await Promise.resolve().then(check).catch((error) => {
      if (error.final) throw error;
      last = error;
    });
    if (value) return value;
  }
  throw new Error(`Timed out waiting for ${what}`, { cause: last });
}
/** IDs of the processes whose command line contains the text. */
export function processes(text) {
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

async function attach(application, env) {
  spawn(application, [], { env, stdio: ['ignore', 'ignore', 'inherit'] });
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
async function startWithWebDriver(application) {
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

/** Ready to open one program as often as needed. Everything it opened is stopped with stop(). */
export function windowOf(application, env) {
  const driver = windows ? null : spawn('tauri-driver', [], { env, stdio: ['ignore', 'ignore', 'inherit'] });
  return {
    start: () => (windows ? attach(application, env) : startWithWebDriver(application)),
    stop: () => {
      driver?.kill();
      // Only a failed run still has the app open.
      if (windows) processes(application).forEach((pid) => process.kill(pid, 'SIGKILL'));
    },
  };
}
