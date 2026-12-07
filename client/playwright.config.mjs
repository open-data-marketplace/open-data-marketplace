import { defineConfig } from '@playwright/test'

// A separate development port supports hosts whose default application port is reserved.
const serverPort = process.env.PLAYWRIGHT_SERVER_PORT ?? '8080'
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
    process.env.PLAYWRIGHT_START_SERVER === '1'
      ? {
          command: `npm run dev -- --host 127.0.0.1 --port ${serverPort} --strictPort`,
          url: serverURL,
          reuseExistingServer: !process.env.CI,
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
