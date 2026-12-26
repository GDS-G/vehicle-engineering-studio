// Drives the app built by `npm run native:build`: create a project, load the sample, move a part and
// close the window. Then open the project again, show an exported file, kill the app, and check both times that the API stops.
// See docs/runbooks/desktop.md.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { chmodSync, closeSync, cpSync, existsSync, mkdirSync, mkdtempSync, openSync, readdirSync, readFileSync, realpathSync, renameSync, rmSync, statSync, utimesSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { glb } from '../e2e/glb.ts';
import { processes, until, windowOf } from './window.mjs';

const windows = process.platform === 'win32';
const app = path.resolve(import.meta.dirname, '..');
const application = path.join(app, 'src-tauri/target/window-test/debug', `ves-desktop${windows ? '.exe' : ''}`);
const repo = process.env.VES_REPO ?? path.resolve(app, '../..');
const python = process.env.VES_PYTHON ?? path.join(repo, windows ? '.venv/Scripts/python.exe' : '.venv/bin/python');
const out = path.resolve(app, '../../Build/desktop-native');
mkdirSync(out, { recursive: true });
// Outside the repository, because the service keeps no drawings below a Git checkout.
const home = mkdtempSync(path.join(realpathSync.native(tmpdir()), 'ves-native-'));
const data = path.join(home, 'projects');
// The app saves into the Downloads folder. On Linux this test has its own; on Windows it removes what it saved.
const config = path.join(home, 'config');
const downloads = path.join(home, 'Downloads');
mkdirSync(config);
mkdirSync(downloads);
writeFileSync(path.join(config, 'user-dirs.dirs'), `XDG_DOWNLOAD_DIR="${downloads}"\n`);
// On Linux, the file `fail` stops the next start of the service, as a broken restored store would.
// The file `slow` makes the next check of a backup take longer.
const fail = path.join(home, 'fail');
const slow = path.join(home, 'slow');
const wrapped = path.join(home, 'python');
if (!windows) {
  const script = `#!/bin/sh\ncase "$*" in *" serve "*) rm "${fail}" 2>/dev/null && exit 3;; *" verify-backup "*) rm "${slow}" 2>/dev/null && sleep 5;; esac\nexec "${python}" "$@"\n`;
  writeFileSync(wrapped, script, { mode: 0o755 });
}
const { start, stop } = windowOf(application, {
  ...process.env,
  ...(!windows && { VES_PYTHON: wrapped }),
  VES_DATA_DIR: data,
  ...(!windows && { XDG_CONFIG_HOME: config }),
});

/** Blender is not installed here, so store an invented export while the service is stopped, or one that waits for a long time. */
function storeExport(project, file, waits = false) {
  const script = `
import json, sqlite3, sys, uuid
from pathlib import Path
from ves.service import ArtifactStore
root, project, revision, waits = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4] == "true"
file = ArtifactStore(root / "artifacts").put(sys.stdin.buffer.read())
row = dict(
    id=str(uuid.uuid4()), project_id=project, key="invented", request="{}", job_type="blender-export",
    params="{}", inputs="[]", base_revision=revision, status="succeeded", attempts=1, max_attempts=1,
    timeout_s=60, next_run=0, created_at="2026-01-01T00:00:00+00:00",
    report=json.dumps({"status": "pass", "preliminary_parts": 1}),
    artifacts=json.dumps([{"name": "assembly.glb", "artifact_id": file.artifact_id, "size_bytes": file.size_bytes}]),
)
if waits:
    row.update(key="waits", status="queued", attempts=0, next_run=4e9, report=None, artifacts="[]")
db = sqlite3.connect(root / "projects.sqlite")
with db:
    db.execute(f"INSERT INTO jobs ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
db.close()
`;
  const args = ['-c', script, data, project.project_id, String(project.revision), String(waits)];
  execFileSync(python, args, { input: Buffer.from(file), stdio: ['pipe', 'inherit', 'inherit'] });
}
/**
 * Fills in the path in a file dialog of Windows, and presses its button. It talks to the two controls themselves,
 * because keys can get lost while the dialog still opens or another window has the focus.
 */
function answerDialog(title, place) {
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
  const file = path.join(home, 'answer.ps1');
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
async function openSettings(window) {
  await settled(window);
  await window.click('//summary[.="Settings and disk space"]');
  await until('the open settings', () => window.script("return document.querySelector('details.settings').open"));
  await settled(window);
}
/** Ends what `hold` began. */
let release = () => {};
/** Stands in for another program that uses a folder, so that nobody can rename it. */
function hold(folder) {
  let end;
  if (windows) {
    const file = openSync(path.join(folder, 'projects.sqlite'), 'r');
    end = () => closeSync(file);
  } else if (process.getuid() === 0) {
    // Linux has no such rule, and root may write everywhere.
    execFileSync('chattr', ['+i', folder]);
    end = () => execFileSync('chattr', ['-i', folder]);
  } else {
    chmodSync(path.dirname(folder), 0o555);
    end = () => chmodSync(path.dirname(folder), 0o755);
  }
  release = () => {
    release = () => {};
    end();
  };
}
async function stops(how, end) {
  assert.ok(processes(data).length > 0, 'the API is running');
  await end();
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
  // An invented picture of random dots, so that its file is as large as a scan. The system file dialog itself cannot be
  // driven from here.
  await window.script(`
    const canvas = document.createElement('canvas');
    canvas.width = 3200;
    canvas.height = 1600;
    const dots = new ImageData(3200, 1600);
    const pixels = new Uint32Array(dots.data.buffer);
    for (let i = 0; i < pixels.length; i++) pixels[i] = 0xff000000 | (Math.random() * 0x1000000);
    canvas.getContext('2d').putImageData(dots, 0, 0);
    const bytes = Uint8Array.from(atob(canvas.toDataURL('image/png').split(',')[1]), (c) => c.charCodeAt(0));
    const list = new DataTransfer();
    list.items.add(new File([bytes], 'invented & größer.png', { type: 'image/png' }));
    const input = document.querySelector('input[type=file]');
    input.files = list.files;
    input.dispatchEvent(new Event('change', { bubbles: true }));
  `);
  await until('the drawing', async () =>
    (await window.text('//*[@aria-label="Drawing accuracy"]')).includes('Not to scale yet'),
  );
  writeFileSync(path.join(out, 'drawing.png'), await window.screenshot());
  const kept = async () => (await window.text('//*[@aria-label="Drawing"]')).includes('Kept with the project');
  await until('the project to keep the drawing', kept);
  const [picture] = readdirSync(path.join(data, 'drawings', project_id));
  const size = statSync(path.join(data, 'drawings', project_id, picture)).size;
  assert.ok(size > 10e6, `the file is large, not ${size} bytes`);
  console.log(`Kept a drawing of ${Math.round(size / 1e6)} MB with the project.`);
  await stops('closed', window.close);

  window = await start();
  await openSettings(window);
  await window.click('//button[.="Back up all projects"]');
  if (windows) answerDialog('Save a backup of all projects', path.join(downloads, 'invented backup.zip'));
  const report = await until('the backup', async () => {
    const text = await window.text('//section[@aria-label="Backup"]');
    assert.doesNotMatch(text, /No backup was saved/);
    if (!text.includes('Saved and checked')) throw new Error(text); // Shown if the time runs out.
    return text;
  }, 60);
  assert.match(report, /1 project, 1 drawing,/);
  assert.ok(report.includes(downloads), `the backup is where the person wanted it: ${report}`);
  const [backup] = readdirSync(downloads);
  assert.match(backup, windows ? /^invented backup\.zip$/ : /^Studio backup \d{4}-\d\d-\d\d \d\d\.\d\d\.zip$/);
  assert.ok(report.includes(path.join(downloads, backup)), 'the window shows the full path of the backup');
  const verify = 'from ves.cli import main; raise SystemExit(main())';
  const verified = JSON.parse(execFileSync(python, ['-c', verify, 'verify-backup', path.join(downloads, backup)]));
  assert.deepEqual([verified.status, verified.projects, verified.drawings], ['ok', 1, 1]);
  writeFileSync(path.join(out, 'backup.png'), await window.screenshot());
  console.log('Saved a backup of all projects, and checked it.');
  await window.click('//button[.="Native window"]');
  await window.click('//button[.="Left"]');
  await window.click('//button[.="Drawing"]');
  await until('the kept drawing', kept);
  assert.match(await window.text('//*[@aria-label="Drawing"]'), /invented & größer\.png/);
  writeFileSync(path.join(out, 'kept.png'), await window.screenshot());
  await window.click('//button[.="Remove"]');
  await window.click('//button[normalize-space(.)="Delete invented & größer.png"]');
  await window.click('//button[.="Delete it"]');
  await until('the file to go', () => !existsSync(path.join(data, 'drawings', project_id, picture)));
  console.log('Showed the kept drawing after a restart, and deleted it.');

  // The backup still has the drawing that is deleted now. A second project shows which store the window has.
  await window.click('//button[.="All projects"]');
  await window.type('//*[@id="project-name"]', 'Made after the backup');
  await window.click('//button[.="Create project"]');
  await window.click('//button[.="All projects"]');
  await openSettings(window);
  const section = () => window.text('//dialog[contains(@class,"restore")]');
  const news = () => window.text('//aside[@aria-label="Restore news"]');
  const choose = async () => {
    await window.click('//button[.="Restore a backup"]');
    if (windows) answerDialog('Choose a backup', path.join(downloads, backup));
    await until('the checked backup', async () => (await section()).includes('has 1 project. The studio has 2 projects now.'));
  };
  const folders = () => readdirSync(home).filter((name) => name.startsWith('projects') && !name.endsWith('.lock')).sort();
  const names = async () => (await read('/v1/projects')).map((each) => each.name).sort();
  await choose();
  storeExport(project, file, true);
  await window.click('//button[.="Restore 1 project"]');
  await until('the refusal', async () => (await section()).includes('A job still runs or waits.'));
  assert.match(await section(), /Jobs tab of: Native window\./);
  assert.deepEqual(folders(), ['projects']);
  await window.click('//dialog//button[.="Close"]');
  const waiting = (await read(`/v1/projects/${project_id}/jobs`)).find((job) => job.status === 'queued');
  await window.script(
    `return window.__TAURI_INTERNALS__.invoke('api_request', { method: 'POST', path: '/v1/jobs/${waiting.job_id}/cancel' }).then((a) => a.body)`,
  );
  console.log('A waiting job stops a restore before it begins.');
  await choose();
  if (!windows) {
    writeFileSync(fail, '');
    await window.click('//button[.="Restore 1 project"]');
    await until('the failed restore', async () => (await section()).includes('Nothing was restored. Your projects are as before: 2 projects.'), 60);
    assert.ok(!existsSync(fail), 'the restored store did not start');
    assert.deepEqual(await names(), ['Made after the backup', 'Native window']);
    assert.deepEqual(folders(), ['projects']);
    writeFileSync(path.join(out, 'restore-failed.png'), await window.screenshot());
    await window.click('//dialog//button[.="Close"]');
    await choose();
    console.log('A restore that failed after the change left the projects as they were.');
  }
  await window.click('//button[.="Restore 1 project"]');
  await until('the restored projects', async () => (await news()).includes('The projects from before are not deleted.'), 60);
  assert.deepEqual(await names(), ['Native window']);
  const [, old] = folders();
  assert.equal(folders().length, 2);
  assert.match(old, /^projects before \d{4}-\d\d-\d\d \d\d\.\d\d$/);
  assert.ok((await news()).includes(path.join(home, old)), 'the window names the folder with the projects from before');
  assert.ok(existsSync(path.join(data, 'drawings', project_id, picture)), 'the drawing is back');
  writeFileSync(path.join(out, 'restored.png'), await window.screenshot());
  console.log('Restored the backup, and kept the projects from before.');
  await stops('closed', window.close);

  // As if the computer had stopped between the two moves of a restore, or after both of them.
  // Then another program holds the projects from before. The way back must stay, whatever the person tries.
  const work = `${data}.restoring`;
  const earlier = path.join(home, old);
  const cutOff = (step) => {
    mkdirSync(work);
    writeFileSync(path.join(work, 'before'), old);
    if (step === 1) renameSync(data, path.join(work, 'new-1'));
  };
  const both = async () => {
    await window.text('//button[.="Made after the backup"]');
    assert.deepEqual(await names(), ['Made after the backup', 'Native window']);
    await until('the end of the restore', () => folders().length === 1);
    assert.deepEqual(folders(), ['projects']);
  };
  const aside = path.join(home, 'aside');
  for (const step of [1, 2]) {
    cpSync(data, aside, { recursive: true });
    cutOff(step);
    hold(earlier);
    window = await start();
    const page = () => window.script('return document.body.innerText');
    await until('the message about the folder', async () => (await page()).includes(`safe in ${earlier}`), 60);
    for (let again = 0; again < 2; again++) {
      await openSettings(window);
      await window.click('//button[.="Restore a backup"]');
      if (windows) answerDialog('Choose a backup', path.join(downloads, backup));
      await until('the backup', async () => (await section()).includes('has 1 project.'), 60);
      await window.click('//button[.="Restore 1 project"]');
      await until('the refusal', async () => (await section()).includes('An earlier restore was not finished.'), 60);
      assert.ok((await section()).includes(`safe in ${earlier}`), await section());
      assert.equal(readFileSync(path.join(work, 'before'), 'utf8'), old);
      assert.ok(existsSync(path.join(earlier, 'projects.sqlite')), 'the projects from before are there');
      // Only the restored store may still be in the place, if that could not be moved either.
      const inPlace = path.join(data, 'projects.sqlite');
      if (step === 1) assert.ok(!existsSync(data), 'no empty store was made');
      else if (existsSync(data)) assert.ok(readFileSync(inPlace).equals(readFileSync(path.join(aside, 'projects.sqlite'))));
      await window.click('//dialog//button[.="Close"]');
      await window.click('//summary[.="Settings and disk space"]');
    }
    release();
    if (step === 1) {
      // The next try brings them back, and stops there.
      await openSettings(window);
      await window.click('//button[.="Restore a backup"]');
      if (windows) answerDialog('Choose a backup', path.join(downloads, backup));
      await until('the backup', async () => (await section()).includes('has 1 project.'), 60);
      await window.click('//button[.="Restore 1 project"]');
      await until('the way back', async () => (await section()).includes('is in its place again, with 2 projects.'), 60);
      await window.click('//dialog//button[.="Close"]');
      await both();
    }
    if (step === 2) {
      await window.close(); // No service runs here.
      await until('the app to stop', () => !processes(application).length);
      window = await start();
      await both();
    }
    if (step === 1) await stops('closed', window.close);
    // For the second round, the projects are as after the restore again.
    if (step === 1) {
      renameSync(data, earlier);
      renameSync(aside, data);
    } else rmSync(aside, { recursive: true });
  }
  console.log('The way back stayed while another program held the projects, and the next start undid the restore.');
  await stops('closed', window.close);

  // The projects can be damaged so much that the service does not start. That is when a backup is needed most.
  const second = path.join(downloads, 'a second backup.zip');
  execFileSync(python, ['-m', 'ves.cli', '--data-dir', data, 'backup', second]);
  const database = path.join(data, 'projects.sqlite');
  for (const name of readdirSync(data)) if (name.startsWith('projects.sqlite-')) rmSync(path.join(data, name));
  writeFileSync(database, 'This is not a database. '.repeat(1000));
  const damaged = readFileSync(database);
  window = await start();
  await until('the message about the damage', () => window.script("return document.body.innerText.includes('Projects could not be loaded.')"), 60);
  await openSettings(window);
  if (!windows) {
    // The check of a backup that the person gave up ends after the check of the next one.
    writeFileSync(slow, '');
    utimesSync(path.join(downloads, backup), new Date(), new Date(Date.now() + 60_000));
    await window.click('//button[.="Restore a backup"]');
    await until('the slow check', () => !existsSync(slow));
    await window.click('//dialog//button[.="Cancel"]');
    utimesSync(second, new Date(), new Date(Date.now() + 120_000));
  }
  await window.click('//button[.="Restore a backup"]');
  if (windows) answerDialog('Choose a backup', second);
  await until('the second backup', async () => (await section()).includes('has 2 projects.'));
  assert.match(await section(), /Your present projects cannot all be read[^]*file is not a database/);
  writeFileSync(path.join(out, 'restore-damaged.png'), await window.screenshot());
  const beside = folders();
  if (!windows) {
    await until('the end of both checks', () => !processes(`verify-backup ${downloads}`).length);
    writeFileSync(fail, '');
    await window.click('//button[.="Restore 2 projects"]');
    await until('the failed restore', async () => (await section()).includes('Nothing was restored. The folder of your projects is in its place again, but it cannot be read.'), 60);
    assert.ok(readFileSync(database).equals(damaged));
    // Nobody can read them, so the note about the way back stays until the next restore.
    assert.deepEqual(folders(), [...beside, 'projects.restoring']);
    assert.ok(existsSync(path.join(work, 'before')));
    await window.click('//dialog//button[.="Close"]');
    await window.click('//button[.="Restore a backup"]');
    await until('the second backup again', async () => (await section()).includes('has 2 projects.'));
  }
  await window.click('//button[.="Restore 2 projects"]');
  await until('the projects of the second backup', async () => (await news()).includes('The projects from before are not deleted.'), 60);
  assert.deepEqual(await names(), ['Made after the backup', 'Native window']);
  const added = folders().filter((name) => !beside.includes(name));
  assert.equal(added.length, 1);
  assert.ok(readFileSync(path.join(home, added[0], 'projects.sqlite')).equals(damaged), 'the damaged projects are kept as they were');
  console.log('Restored the backup that the window showed, in the place of damaged projects.');
  await stops('killed', () => processes(application).forEach((pid) => process.kill(pid, 'SIGKILL')));
} finally {
  stop();
  release();
  rmSync(home, { recursive: true, force: true, maxRetries: 20, retryDelay: 250 });
}
process.exit(); // Playwright may still hold its connection to the closed window.
