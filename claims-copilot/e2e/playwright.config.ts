import { defineConfig, devices } from '@playwright/test';

// Starts copilot-api with the free fake model, then runs the UI and API tests against it.
// Needs the Python venv from ../requirements.txt (PYTHON env var points at it; defaults to `python`).
const PORT = 8765;
const python = process.env.PYTHON ?? 'python';

export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  retries: process.env.CI ? 1 : 0,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: 'retain-on-failure',
    // Only needed where Playwright can't download its own browser (e.g. a sandbox): point at an existing Chromium.
    launchOptions: process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {},
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: `${python} -m uvicorn api:app --host 127.0.0.1 --port ${PORT}`,
    cwd: '..',
    url: `http://127.0.0.1:${PORT}/health`,
    env: {
      COPILOT_MODE: 'fake', FEEDBACK_FILE: 'data/feedback-e2e.jsonl', DEMO_LOGIN: '1',
      CLAIMSTREAM_JWT_SECRET: 'e2e-only-secret-at-least-32-bytes-long',
    },
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
