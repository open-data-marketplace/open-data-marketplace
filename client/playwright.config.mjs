import { defineConfig } from '@playwright/test'

// A separate development port supports hosts whose default application port is reserved.
const gate = process.env.npm_lifecycle_event === 'test:ux-gate' && !process.env.E2E_BASE_URL
const serverPort = process.env.PLAYWRIGHT_SERVER_PORT ?? (gate ? '18570' : '8080')
const serverURL = `http://127.0.0.1:${serverPort}`

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  fullyParallel: false,
  retries: 0,
  timeout: 60000,
  reporter: 'line',
  // CI opts into the existing Vite development server; local evidence runs may reuse their own server.
  webServer:
    gate || process.env.PLAYWRIGHT_START_SERVER === '1'
      ? {
          command: `npm run dev -- --host 127.0.0.1 --port ${serverPort} --strictPort`,
          // The gate owns its Vite process. Wait for its address without probing an unopened port.
          ...(gate
            ? { wait: { stdout: /Local:.*127\.0\.0\.1/ } }
            : { url: serverURL, reuseExistingServer: !process.env.CI }),
          timeout: 60000,
        }
      : undefined,
  use: {
    baseURL: process.env.E2E_BASE_URL ?? serverURL,
    viewport: { width: 1600, height: 1000 },
    trace: 'off',
    screenshot: 'off',
    video: 'off',
    launchOptions: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE
      ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE }
      : {},
  },
})
