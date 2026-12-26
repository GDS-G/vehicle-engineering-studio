// Opens the desktop window for a test and works it like a person: click, type, read, close.
// Linux uses WebDriver. On Windows, Playwright attaches to the debugging port of WebView2, which only a
// test may open: `npm run native:build` sets it in the test build, and the test of the installed app
// sets it from outside. See docs/runbooks/desktop.md.
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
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

/**
 * Fills in the path in a file dialog of Windows, and presses its button. It talks to the two controls themselves,
 * because keys can get lost while the dialog still opens or another window has the focus.
 */
export function answerDialog(title, place) {
  const script = `
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class Dialog {
  delegate bool Each(IntPtr window, IntPtr data);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr FindWindow(string kind, string title);
  [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr parent, Each each, IntPtr data);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr window, StringBuilder text, int size);
  [DllImport("user32.dll")] static extern int GetDlgCtrlID(IntPtr window);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr SendMessage(IntPtr window, uint message, IntPtr a, IntPtr b);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr SendMessage(IntPtr window, uint message, IntPtr size, StringBuilder text);
  [DllImport("user32.dll")] static extern bool PostMessage(IntPtr window, uint message, IntPtr a, IntPtr b);
  public static bool Open(string title) { return FindWindow("#32770", title) != IntPtr.Zero; }
  /** The controls that were found, or an empty text once the path stands in the dialog and its button is pressed. */
  public static string Answer(string title, string place) {
    IntPtr dialog = FindWindow("#32770", title), name = IntPtr.Zero, button = IntPtr.Zero;
    var seen = new List<string>();
    EnumChildWindows(dialog, delegate(IntPtr window, IntPtr data) {
      var kind = new StringBuilder(100);
      GetClassName(window, kind, 100);
      int id = GetDlgCtrlID(window);
      seen.Add(kind + " " + id + (IsWindowVisible(window) ? "" : " hidden"));
      if (kind.ToString() == "Edit" && (id == 1001 || id == 1148) && IsWindowVisible(window)) name = window;
      if (kind.ToString() == "Button" && id == 1 && IsWindowVisible(window)) button = window;
      return true;
    }, IntPtr.Zero);
    if (name == IntPtr.Zero || button == IntPtr.Zero) return String.Join(", ", seen);
    // As if typed. The dialog ignores a text that was only set, and takes the name that it suggested.
    SendMessage(name, 0x00B1, IntPtr.Zero, (IntPtr)(-1)); // EM_SETSEL, everything
    foreach (char letter in place) SendMessage(name, 0x0102, (IntPtr)letter, (IntPtr)1); // WM_CHAR
    var now = new StringBuilder(1000);
    SendMessage(name, 0x000D, (IntPtr)1000, now); // WM_GETTEXT
    if (now.ToString() != place) return "The name is " + now;
    PostMessage(button, 0x00F5, IntPtr.Zero, IntPtr.Zero); // BM_CLICK
    return "";
  }
}
'@
$state = 'The dialog did not open.'
$end = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $end) {
  Start-Sleep -Milliseconds 500
  if ([Dialog]::Open($env:VES_TITLE)) {
    $state = [Dialog]::Answer($env:VES_TITLE, $env:VES_PLACE)
    if ($state -eq '') {
      $state = 'The dialog did not close after its button was pressed.'
      Start-Sleep -Seconds 2
      if (-not [Dialog]::Open($env:VES_TITLE)) { exit 0 }
    }
  }
}
throw $state`;
  const env = { ...process.env, VES_PLACE: place, VES_TITLE: title };
  const file = path.join(mkdtempSync(path.join(tmpdir(), 'ves-dialog-')), 'answer.ps1');
  writeFileSync(file, script);
  execFileSync('powershell', ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', file], { env, stdio: 'inherit' });
}
/** The start page moves while its lists load, so a click could miss. */
const settled = (window) => {
  let last, same = 0;
  return until('the page to stand still', async () => {
    const now = await window.script(
      "return [...document.querySelectorAll('button, summary')].map((e) => Math.round(e.getBoundingClientRect().top)).join()",
    );
    same = now === last ? same + 1 : 0;
    last = now;
    return same >= 4;
  });
};
/** Opens the settings on the start page. */
export async function openSettings(window) {
  await settled(window);
  await window.click('//summary[.="Settings and disk space"]');
  await until('the open settings', () => window.script("return document.querySelector('details.settings').open"));
  await settled(window);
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
