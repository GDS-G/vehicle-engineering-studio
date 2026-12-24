// Opens the installed app as a new user would: create a project, build one CAD part, close, open again,
// and build the sample car.
//   node scripts/package-smoke.mjs "<folder of the installed app>" <file name of the program>
// The app must do this alone. The test hides what a developer has: the repository's own Python, the
// settings that point to it, and every other Python on the path.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { processes, until, windowOf } from './window.mjs';

const [folder, program] = process.argv.slice(2);
const repo = path.resolve(import.meta.dirname, '../../..');
const out = path.join(repo, 'Build/desktop-package');
mkdirSync(out, { recursive: true });
// Not in the repository: a vehicle build refuses to write into a Git checkout.
const data = mkdtempSync(path.join(tmpdir(), 'ves data with spaces '));
const application = path.join(path.resolve(folder), program);
assert.ok(existsSync(application), `${application} exists`);

const env = { ...process.env, VES_DATA_DIR: data };
for (const name of Object.keys(env)) {
  if (/^(VES_(REPO|PYTHON|BLENDER_PATH|GLTF_VALIDATOR_PATH)|VIRTUAL_ENV|UV_.*|PYTHON.*)$/i.test(name)) delete env[name];
}
// Wrong on purpose. An app that listens to them would not start.
if (process.platform === 'win32') Object.assign(env, { PYTHONHOME: 'C:\\nowhere', PYTHONPATH: 'C:\\nowhere' });
const venv = path.join(repo, '.venv');
const hidden = `${venv}-hidden`;
if (existsSync(venv)) renameSync(venv, hidden);

const { start, stop } = windowOf(application, env);
try {
  const began = Date.now();
  let window = await start();
  const shot = async (name) => writeFileSync(path.join(out, `${name}.png`), await window.screenshot());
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
  if (existsSync(hidden)) renameSync(hidden, venv);
}
process.exit(); // Playwright may still hold its connection to the closed window.
