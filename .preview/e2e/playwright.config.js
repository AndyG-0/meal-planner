// Smoke tests for a running preview (or edge) copy: `npx playwright test` with BASE_URL set to the
// app's URL. claude-queue runs them after the seed on demo previews (`e2e` in ../preview.toml), and
// .github/workflows/e2e.yml runs them on every PR.
import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  // The Vite dev server compiles each page on its first request, which is slow on the preview server
  timeout: 90_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 1,
  reporter: [['list']],
  use: {
    baseURL: process.env.BASE_URL || 'http://localhost:3080',
    navigationTimeout: 60_000,
    trace: 'off',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})
