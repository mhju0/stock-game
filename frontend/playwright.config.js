import { defineConfig, devices } from '@playwright/test'
import process from 'node:process'

const port = Number(process.env.E2E_PORT || 4173)
const baseURL = `http://127.0.0.1:${port}`

export default defineConfig({
  testDir: './e2e',
  // Every test mocks the API on its own page, so all of them can run side by side.
  fullyParallel: true,
  // Three workers leave a core for the shared dev server on a 4-vCPU runner;
  // a fourth gained only ~4% locally.
  workers: 3,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL,
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: {
    command: `npm run dev -- --host 127.0.0.1 --port ${port} --strictPort`,
    url: baseURL,
    reuseExistingServer: false,
    env: { VITE_API_URL: 'http://127.0.0.1:8000' },
  },
})
