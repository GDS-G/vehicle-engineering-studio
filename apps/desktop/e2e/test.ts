import { test as base } from '@playwright/test';

export { expect, type Page } from '@playwright/test';

/** The tests share one service, which runs one job at a time. A job may first wait for the CAD parts of other tests. */
export const QUEUE = { timeout: 90_000 };

/**
 * Chromium picks a random local port for each connection on newer Windows, and now and then that fails with
 * ERR_NO_BUFFER_SPACE although ports are free (https://issues.chromium.org/issues/572515601).
 * Chromium takes only the last switch of a name, so the features that Playwright 1.63 turns off are repeated here.
 * Playwright 1.65 turns this one off itself. Remove this list with that update.
 */
const DISABLED = [
  'TcpPortRandomizationWin',
  'AvoidUnnecessaryBeforeUnloadCheckSync',
  'DestroyProfileOnBrowserClose',
  'DialMediaRouteProvider',
  'GlobalMediaControls',
  'HttpsUpgrades',
  'LensOverlay',
  'MediaRouter',
  'PaintHolding',
  'ThirdPartyStoragePartitioning',
  'BlockOriginHeaderModificationOnRedirect',
  'Translate',
  'AutoDeElevate',
  'OptimizationHints',
  'msForceBrowserSignIn',
  'msEdgeUpdateLaunchServicesPreferredVersion',
];

/** The window only says that no answer arrived. A failed test also prints the browser's own reason. */
export const test = base.extend<{ failedRequests: void }>({
  launchOptions: [
    async ({ launchOptions }, use) => {
      await use({ ...launchOptions, args: [...(launchOptions.args ?? []), `--disable-features=${DISABLED}`] });
    },
    { scope: 'worker' },
  ],
  failedRequests: [
    async ({ page }, use, info) => {
      const start = Date.now();
      const failed: string[] = [];
      page.on('requestfailed', (request) => {
        const { pathname } = new URL(request.url());
        const reason = request.failure()?.errorText;
        failed.push(`${Date.now() - start} ms ${request.method()} ${pathname} ${reason}`);
      });
      await use();
      if (failed.length && info.status !== info.expectedStatus) {
        console.log(`Requests that failed in "${info.title}":\n  ${failed.join('\n  ')}`);
      }
    },
    { auto: true },
  ],
});
