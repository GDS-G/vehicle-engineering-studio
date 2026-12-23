import { test as base } from '@playwright/test';

export { expect, type Page } from '@playwright/test';

/** The window only says that no answer arrived. A failed test also prints the browser's own reason. */
export const test = base.extend<{ failedRequests: void }>({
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
