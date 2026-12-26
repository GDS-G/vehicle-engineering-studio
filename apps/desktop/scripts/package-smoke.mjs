// Opens the installed app as a new user would: create a project, build one CAD part, close, open again,
// build the sample car, save a backup and restore it.
//   node scripts/package-smoke.mjs "<folder of the installed app>" <file name of the program>
// With a third word it tests a new version over an older one, in the folder where the app keeps projects by itself:
//   before   the older version makes a project with a changed size, a kept drawing and a build
//   after    the new version still has all of it, and builds the project again
//   removed  after uninstalling, the files are still there
// The app must do this alone. The test hides what a developer has: the repository's own Python, the
// settings that point to it, and every other Python on the path.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import path from 'node:path';
import { answerDialog, openSettings, processes, until, windowOf } from './window.mjs';

const [folder, program, step] = process.argv.slice(2);
assert.ok([undefined, 'before', 'after', 'removed'].includes(step), `${step} is a step`);
const repo = path.resolve(import.meta.dirname, '../../..');
const out = path.join(repo, 'Build/desktop-package');
mkdirSync(out, { recursive: true });
// Not in the repository: a vehicle build refuses to write into a Git checkout.
const own = process.platform === 'win32' ? process.env.APPDATA : (process.env.XDG_DATA_HOME ?? path.join(homedir(), '.local/share'));
const data = step ? path.join(own, 'studio.ves.desktop', 'projects') : mkdtempSync(path.join(tmpdir(), 'ves data with spaces '));
const application = path.join(path.resolve(folder), program);
assert.equal(existsSync(application), step !== 'removed', `${application} is there, or removed`);

const env = { ...process.env, VES_DATA_DIR: data };
// Backups go here. On Linux the app uses the Downloads folder, so this test has its own.
const downloads = mkdtempSync(path.join(realpathSync.native(tmpdir()), 'ves backups & more '));
if (process.platform !== 'win32') {
  writeFileSync(path.join(downloads, 'user-dirs.dirs'), `XDG_DOWNLOAD_DIR="${downloads}"\n`);
  env.XDG_CONFIG_HOME = downloads;
}
if (step) delete env.VES_DATA_DIR;
for (const name of Object.keys(env)) {
  if (/^(VES_(REPO|PYTHON|BLENDER_PATH|GLTF_VALIDATOR_PATH)|VIRTUAL_ENV|UV_.*|PYTHON.*)$/i.test(name)) delete env[name];
}
// Wrong on purpose. An app that listens to them would not start.
if (process.platform === 'win32') Object.assign(env, { PYTHONHOME: 'C:\\nowhere', PYTHONPATH: 'C:\\nowhere' });
const venv = path.join(repo, '.venv');
const hidden = `${venv}-hidden`;
if (existsSync(venv)) renameSync(venv, hidden);
process.on('exit', () => existsSync(hidden) && renameSync(hidden, venv));

/** What the older version left, for the steps after it. */
const NOTES = path.join(out, 'before.json');
/** The kept files with their SHA-256. The database is not among them, because a new version may write to it. */
function files() {
  if (!existsSync(data)) return {};
  const found = readdirSync(data, { recursive: true, withFileTypes: true }).filter((entry) => entry.isFile());
  const names = found.map((entry) => path.relative(data, path.join(entry.parentPath, entry.name)).replaceAll('\\', '/'));
  const kept = names.filter((name) => /^(artifacts|drawings)\//.test(name)).sort();
  return Object.fromEntries(kept.map((name) => [name, createHash('sha256').update(readFileSync(path.join(data, name))).digest('hex')]));
}
/** The files of the database with their SHA-256. They stay the same only while no program runs. */
function database() {
  const names = readdirSync(data).filter((name) => name.startsWith('projects.sqlite'));
  return Object.fromEntries(names.map((name) => [name, createHash('sha256').update(readFileSync(path.join(data, name))).digest('hex')]));
}
/** Fails if anything of `was` is gone or different. A new version may add something. */
function stillThere(was, is, where = '') {
  if (was === null || typeof was !== 'object') return assert.deepEqual(is, was, `${where} is as before`);
  assert.ok(is !== null && typeof is === 'object', `${where} is there`);
  if (Array.isArray(was)) assert.equal(is.length, was.length, `${where} has as many entries as before`);
  for (const key of Object.keys(was)) stillThere(was[key], is[key], `${where}/${key}`);
}
/** Everything that the window can read about each project. */
async function everything(window) {
  const read = async (route) => {
    const { status, body } = await window.script(
      `return window.__TAURI_INTERNALS__.invoke('api_request', { method: 'GET', path: ${JSON.stringify(route)} });`,
    );
    assert.equal(status, 200, `${route}: ${body}`);
    return JSON.parse(body);
  };
  const by = (list, id) => Object.fromEntries(list.map((each) => [each[id], each]));
  const projects = await read('/v1/projects');
  for (const project of projects) {
    const at = `/v1/projects/${project.project_id}`;
    project.revisions = by(await read(`${at}/revisions?limit=100`), 'revision');
    for (const number of Object.keys(project.revisions)) {
      project.revisions[number].snapshot = await read(`${at}/snapshot?revision=${number}`);
    }
    project.jobs = by(await read(`${at}/jobs`), 'job_id');
    project.drawings = await read(`${at}/drawings`);
  }
  return { projects: by(projects, 'project_id'), settings: await read('/v1/settings') };
}
const bothStop = () => until('the app and its service to stop', () => !processes(application).length && !processes(data).length);
const NAME = 'invented & größer.png';
const CANCEL = `return document.body.innerText.includes('Cancel build');`;
async function build(window) {
  await window.click('//button[@role="tab"][.="Build"]');
  await window.click('//button[starts-with(.,"Build revision")][not(@disabled)]');
  const began = Date.now();
  await until('the start of the build', () => window.script(CANCEL));
  await until('the vehicle', async () => !(await window.script(CANCEL)), 1500);
  assert.match(await window.text('//section[@aria-label="Build result"]'), /Built, and its checks passed/);
  console.log(`Built the vehicle in ${Math.round((Date.now() - began) / 1000)} s.`);
}
async function drawingIsKept(window) {
  await until('the kept drawing', async () => {
    const panel = await window.text('//*[@aria-label="Drawing"]');
    return panel.includes(NAME) && panel.includes('Kept with the project');
  });
}

async function before(window, shot) {
  assert.deepEqual(files(), {}, 'nothing was kept here before');
  await window.click('//button[.="Open a sample car"]');
  await until('the sample car', async () => (await window.text('//*[@data-testid="revision"]')) === 'Revision 8');
  await window.click('//button[.="Edit sizes"]');
  const width = '//input[@aria-label="Width in millimetres"]';
  await window.press(width, 'End');
  await window.type(width, '.5');
  assert.equal(await window.value(width), '1810.5');
  await window.click('//button[.="Save sizes"]');
  await until('the new size', async () => (await window.text('//*[@data-testid="revision"]')) === 'Revision 9');

  await window.click('//button[.="Left"]');
  await window.click('//button[.="Drawing"]');
  await until('the drawing panel', () => window.text('//button[.="Load drawing"]'));
  await window.script(`
    const canvas = document.createElement('canvas');
    [canvas.width, canvas.height] = [400, 200];
    canvas.getContext('2d').fillRect(100, 90, 200, 20);
    const bytes = Uint8Array.from(atob(canvas.toDataURL('image/png').split(',')[1]), (c) => c.charCodeAt(0));
    const list = new DataTransfer();
    list.items.add(new File([bytes], '${NAME}', { type: 'image/png' }));
    const input = document.querySelector('input[type=file]');
    input.files = list.files;
    input.dispatchEvent(new Event('change', { bubbles: true }));
  `);
  await drawingIsKept(window);
  await window.click('//button[.="Turn 90° left"]');
  const views = async () => Object.values((await everything(window)).projects)[0].drawings.views;
  await until('the turned drawing to be saved', async () => (await views())[0]?.quarter_turns);
  await build(window);
  await shot('upgrade-before');

  const state = await everything(window);
  const [project] = Object.values(state.projects);
  assert.equal(project.revisions[9].snapshot.vehicle_spec.width_mm, 1810.5);
  assert.equal(Object.keys(project.jobs).length, 1);
  await window.close();
  await bothStop();
  const kept = files();
  assert.ok(Object.keys(kept).some((name) => name.startsWith('drawings/')) && Object.keys(kept).length > 2, 'files were kept');
  writeFileSync(NOTES, JSON.stringify({ state, files: kept }));
  console.log(`Left one project with 9 revisions, a build, a drawing and ${Object.keys(kept).length} files.`);
}

async function after(window, shot) {
  const was = JSON.parse(readFileSync(NOTES, 'utf8'));
  // The window exists before its page is loaded.
  await until('the old project in the list', () => window.text('//button[.="Sample car"]'), 180);
  stillThere(was.state, await everything(window));
  stillThere(was.files, files());
  console.log('The new version reads everything as it was.');
  await window.click('//button[.="Sample car"]');
  await until('the old project', async () => (await window.text('//*[@data-testid="revision"]')) === 'Revision 9');
  await window.click('//button[.="Left"]');
  await window.click('//button[.="Drawing"]');
  await drawingIsKept(window);
  await window.click('//button[@role="tab"][.="Build"]');
  assert.match(await window.text('//section[@aria-label="Build result"]'), /Built, and its checks passed/);
  await shot('upgrade-after');
  console.log('The window shows the old project, its drawing and its build.');

  await build(window);
  const state = await everything(window);
  stillThere(was.state, state);
  assert.equal(Object.keys(Object.values(state.projects)[0].jobs).length, 2, 'the new build stands beside the old one');
  await shot('upgrade-built');
  await window.close();
  await bothStop();
  const kept = files();
  stillThere(was.files, kept);
  writeFileSync(NOTES, JSON.stringify({ ...was, files: kept, database: database() }));
  console.log(`After a new build everything old is as it was. ${Object.keys(kept).length} files now.`);
}

/** The buttons in the settings, with the Python and the service of the package. */
async function backUpAndRestore(window, shot) {
  const file = path.join(downloads, 'invented backup.zip');
  const was = await everything(window);
  const kept = files();
  await window.click('//button[.="All projects"]');
  await openSettings(window);
  await window.click('//button[.="Back up all projects"]');
  if (process.platform === 'win32') answerDialog('Save a backup of all projects', file);
  await until('the backup', async () => {
    const text = await window.text('//section[@aria-label="Backup"]');
    if (text.includes('No backup was saved')) throw Object.assign(new Error(text), { final: true });
    return text.includes('Saved and checked: 2 projects') && text.includes(downloads);
  }, 300);
  await window.type('//*[@id="project-name"]', 'Made after the backup');
  await window.click('//button[.="Create project"]');
  await window.click('//button[.="All projects"]');
  await openSettings(window);
  await window.click('//button[.="Restore a backup"]');
  if (process.platform === 'win32') answerDialog('Choose a backup', file);
  const dialog = () => window.text('//dialog[contains(@class,"restore")]');
  await until('the checked backup', async () => (await dialog()).includes('has 2 projects. The studio has 3 projects now.'), 300);
  await shot('restore');
  await window.click('//dialog//button[.="Restore 2 projects"]');
  await until('the restored projects', async () => {
    const failed = await window.script(`return document.querySelector('dialog.restore [role="alert"]')?.innerText;`);
    if (failed) throw Object.assign(new Error(failed), { final: true });
    return (await window.text('//aside[@aria-label="Restore news"]')).includes('The projects from before are not deleted.');
  }, 300);
  const is = await everything(window);
  stillThere(was, is);
  assert.equal(Object.keys(is.projects).length, 2);
  stillThere(kept, files());
  const beside = readdirSync(path.dirname(data)).filter((name) => name.startsWith(`${path.basename(data)} before `));
  assert.equal(beside.length, 1, 'the projects from before are beside it');
  assert.ok(existsSync(path.join(path.dirname(data), beside[0], 'projects.sqlite')));
  await shot('restored');
  console.log('Saved a backup, and restored it. The projects from before are still there.');
}

if (step === 'removed') {
  const was = JSON.parse(readFileSync(NOTES, 'utf8'));
  stillThere(was.files, files());
  assert.ok(was.database['projects.sqlite'], 'the step before noted the database');
  assert.deepEqual(database(), was.database, 'the database is the same');
  console.log(`The program is gone. The projects and all their files are still in ${data}.`);
  rmSync(downloads, { recursive: true, force: true });
  process.exit();
}
const { start, stop } = windowOf(application, env);
try {
  const began = Date.now();
  let window = await start();
  const shot = async (name) => writeFileSync(path.join(out, `${name}.png`), await window.screenshot());
  if (step) {
    await (step === 'before' ? before : after)(window, shot);
    stop();
      process.exit();
  }
  await window.type('//*[@id="project-name"]', 'First project');
  await window.click('//button[.="Create project"]');
  await until('the new project', async () => (await window.text('//*[@data-testid="revision"]')) === 'Revision 0', 180);
  console.log(`Started and created a project after ${Math.round((Date.now() - began) / 1000)} s.`);
  assert.ok(processes(data).length > 0, 'the service is running');

  await window.click('//button[@role="tab"][.="Jobs"]');
  await window.click('//button[.="New job"]');
  const recipe = readFileSync(path.join(repo, 'fixtures/cad/box.json'), 'utf8');
  const chooseRecipe = `
    const input = document.querySelector('form[aria-label="New job"] input[type=file]');
    if (!input) return false;
    const list = new DataTransfer();
    list.items.add(new File([${JSON.stringify(recipe)}], 'box.json', { type: 'application/json' }));
    input.files = list.files;
    input.dispatchEvent(new Event('change', { bubbles: true }));
    return true;
  `;
  await until('the form for a new job', () => window.script(chooseRecipe));
  await window.click('//button[.="Start job"][not(@disabled)]');
  const row = '//table//tr[contains(.,"Build CAD part")]';
  await until('the CAD part', async () => {
    const text = await window.text(row);
    if (/Failed|Cancelled/.test(text)) {
      await shot('failed');
      throw Object.assign(new Error(`The CAD part was not built: ${text}`), { final: true });
    }
    return text.includes('Succeeded');
  }, 300);
  console.log(`Built a CAD part after ${Math.round((Date.now() - began) / 1000)} s.`);
  await shot('part');
  await window.close();
  await until('the app and its service to stop', () => !processes(application).length && !processes(data).length);

  window = await start();
  await window.click('//button[.="First project"]');
  await until('the saved project', async () => (await window.text('//*[@data-testid="revision"]')) === 'Revision 1');
  console.log('Opened the saved project again.');

  // A complete vehicle, as a new user gets it from the start page.
  await window.click('//button[.="All projects"]');
  // Closed, because there is a project.
  await window.click('//summary[.="First steps"]');
  await window.click('//button[.="Open a sample car"]');
  await window.click('//button[.="Go to Build"]');
  await window.click('//button[starts-with(.,"Build revision")][not(@disabled)]');
  const building = Date.now();
  await until('the start of the build', () => window.script(`return document.body.innerText.includes('Cancel build');`));
  await until('the vehicle', async () => !(await window.script(`return document.body.innerText.includes('Cancel build');`)), 1500);
  const result = await window.text('//section[@aria-label="Build result"]');
  assert.match(result, /Built, and its checks passed/);
  // It appears without a press.
  await until('the vehicle in the view', () =>
    window.script(`return document.querySelector('[aria-label="Build in the view"]')?.innerText.includes('Build of revision');`),
  );
  await new Promise((resolve) => setTimeout(resolve, 3000)); // The camera moves to the vehicle first.
  await shot('vehicle');
  console.log(`Built the sample car in ${Math.round((Date.now() - building) / 1000)} s.`);
  await backUpAndRestore(window, shot);
  await window.close();
  await until('the app and its service to stop', () => !processes(application).length && !processes(data).length);

  // Only the installer marks its program, and it is tested on Windows alone.
  if (process.platform === 'win32') {
    const script = path.join(folder, 'service/serve.py');
    renameSync(script, `${script}.away`);
    window = await start();
    await until('the message about missing files', () =>
      window.script(`return document.body.innerText.includes('Install it again');`),
    );
    console.log('Said that files are missing.');
    await window.close();
    await until('the app to stop', () => !processes(application).length);
    renameSync(`${script}.away`, script);
  }
} finally {
  stop();
}
process.exit(); // Playwright may still hold its connection to the closed window.
