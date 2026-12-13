import { defineConfig } from '@playwright/test'

const port = 8097
export default defineConfig({
  testDir: 'e2e',
  // Testlar bitta bazaga yozadi, shuning uchun ketma-ket
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${port}`, channel: 'chrome', viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true,
    deviceScaleFactor: 2, trace: 'retain-on-failure',
  },
  webServer: {
    command: `uv run python -m tests.e2e_server ${port}`, cwd: '..', url: `http://127.0.0.1:${port}/api/health`, timeout: 120_000,
    gracefulShutdown: { signal: 'SIGINT', timeout: 10_000 },
  },
})
