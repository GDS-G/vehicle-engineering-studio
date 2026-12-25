// Drives the app built by `npm run native:build`: create a project, load the sample, move a part and
// close the window. Then open the project again, show an exported file, kill the app, and check both times that the API stops.
// See docs/runbooks/desktop.md.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { glb } from '../e2e/glb.ts';
import { processes, until, windowOf } from './window.mjs';

const windows = process.platform === 'win32';
const app = path.resolve(import.meta.dirname, '..');
const application = path.join(app, 'src-tauri/target/window-test/debug', `ves-desktop${windows ? '.exe' : ''}`);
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
const { start, stop } = windowOf(application, {
  ...process.env,
  VES_DATA_DIR: data,
  ...(!windows && { XDG_CONFIG_HOME: config }),
});

const repo = process.env.VES_REPO ?? path.resolve(app, '../..');
const python = process.env.VES_PYTHON ?? path.join(repo, windows ? '.venv/Scripts/python.exe' : '.venv/bin/python');
/** Blender is not installed here, so store an invented export while the service is stopped. */
function storeExport(project, file) {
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
/** Types a path into the system dialog that asks where to save, and presses Enter. */
function answerDialog(place) {
  const keys = place.replace(/[+^%~(){}[\]]/g, '{$&}');
  const script = `
$shell = New-Object -ComObject WScript.Shell
for ($i = 0; $i -lt 60 -and -not $shell.AppActivate('Save a backup of all projects'); $i++) { Start-Sleep -Milliseconds 500 }
if ($i -eq 60) { throw 'The dialog did not open.' }
Start-Sleep -Seconds 1
$shell.SendKeys($env:VES_KEYS + '{ENTER}')`;
  execFileSync('powershell', ['-NoProfile', '-Command', script], { env: { ...process.env, VES_KEYS: keys }, stdio: 'inherit' });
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
  await window.click('//summary[.="Settings and disk space"]');
  await window.click('//button[.="Back up all projects"]');
  if (windows) answerDialog(path.join(downloads, 'invented backup.zip'));
  const report = await until('the backup', async () => {
    const text = await window.text('//section[@aria-label="Backup"]');
    assert.doesNotMatch(text, /No backup was saved/);
    return text.includes('Saved and checked') && text;
  });
  assert.match(report, /1 project, 1 drawing,/);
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
  await stops('killed', () => processes(application).forEach((pid) => process.kill(pid, 'SIGKILL')));
} finally {
  stop();
  rmSync(home, { recursive: true, force: true, maxRetries: 20, retryDelay: 250 });
}
process.exit(); // Playwright may still hold its connection to the closed window.
