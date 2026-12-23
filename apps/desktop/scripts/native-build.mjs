// Builds the debug app that `npm run native:smoke` drives. On Windows the test attaches through a
// debugging port. The port is set only in this test build, never in tauri.conf.json: any program on
// the computer could control a window that has it open. The build has its own target directory, so it
// never replaces the normal debug app.
import { spawnSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const app = path.resolve(import.meta.dirname, '..');
const { windows } = JSON.parse(readFileSync(path.join(app, 'src-tauri/tauri.conf.json'), 'utf8')).app;
// Setting this field replaces the arguments that wry passes by default, so they are repeated here.
const additionalBrowserArgs =
  '--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection --remote-debugging-port=9222';
const out = path.resolve(app, '../../Build/desktop-native');
mkdirSync(out, { recursive: true });
const config = path.join(out, 'tauri.test.conf.json');
writeFileSync(config, JSON.stringify({ app: { windows: windows.map((w) => ({ ...w, additionalBrowserArgs })) } }));
const tauri = path.join(app, 'node_modules/@tauri-apps/cli/tauri.js');
const args = [tauri, 'build', '--debug', '--no-bundle', '--config', config, '--', '--locked'];
const env = { ...process.env, CARGO_TARGET_DIR: path.join(app, 'src-tauri/target/window-test') };
process.exit(spawnSync(process.execPath, args, { cwd: app, env, stdio: 'inherit' }).status ?? 1);
