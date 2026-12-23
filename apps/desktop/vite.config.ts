import react from '@vitejs/plugin-react';
import { defineConfig, type ProxyOptions } from 'vite';

// scripts/studio.mjs starts the API and sets both values. The browser never receives the token.
const target = process.env.VES_SIDECAR_URL;
const token = process.env.VES_SIDECAR_TOKEN;

const api: ProxyOptions | undefined =
  target && token
    ? {
        target,
        headers: { authorization: `Bearer ${token}` },
        configure(proxy) {
          // The API closes its connection to the proxy after each answer. That is not for the browser: it
          // would open a new connection for every request, and on Windows a few of those fail.
          proxy.on('proxyRes', (answer) => {
            delete answer.headers.connection;
          });
        },
        bypass(request, response) {
          // The proxy adds credentials, so refuse calls that another website makes through it.
          const { origin, host } = request.headers;
          const site = request.headers['sec-fetch-site'];
          const foreign = origin !== undefined && origin !== `http://${host}`;
          if (foreign || site === 'cross-site' || site === 'same-site') {
            response!.statusCode = 403;
            response!.end(JSON.stringify({ detail: 'Cross-origin request refused' }));
            return false;
          }
          return undefined;
        },
      }
    : undefined;
const proxy = api ? { '/v1': api } : undefined;

export default defineConfig({
  plugins: [react()],
  clearScreen: false,
  build: { target: 'es2022', chunkSizeWarningLimit: 900 },
  server: { host: '127.0.0.1', strictPort: true, proxy, watch: { ignored: ['**/src-tauri/**'] } },
  preview: { host: '127.0.0.1', strictPort: true, proxy },
  test: { include: ['src/**/*.test.ts', 'sidecar/*.test.ts'] },
} as Parameters<typeof defineConfig>[0]);
