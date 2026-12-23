import path from 'node:path';
import { defineConfig } from '@playwright/test';

const port = 4179;
const data = path.resolve(import.meta.dirname, '../../Build/desktop-e2e', `${Date.now()}`);
// Workers load this file again. Keep the first value, so they agree with the server.
process.env.VES_E2E_DATA ??= data;

export default defineConfig({
  testDir: 'e2e',
  outputDir: '../../Build/desktop-e2e/results',
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 1440, height: 900 },
    launchOptions: process.env.VES_CHROMIUM ? { executablePath: process.env.VES_CHROMIUM } : {},
  },
  // Runs the production build against the real API with an empty store. Build first.
  webServer: {
    command: `node scripts/studio.mjs --preview --port ${port} --data-dir "${process.env.VES_E2E_DATA}"`,
    url: `http://127.0.0.1:${port}`,
    reuseExistingServer: false,
    stdout: 'pipe',
    gracefulShutdown: { signal: 'SIGTERM', timeout: 5000 },
  },
});
