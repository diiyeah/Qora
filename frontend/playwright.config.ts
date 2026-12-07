import path from 'path';
import { defineConfig, devices } from '@playwright/test';

const repoRoot = path.resolve(__dirname, '..');
const baseURL = process.env.PLAYWRIGHT_BASE_URL || 'http://localhost:3000';
const backendHealthURL = (process.env.QORA_API_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '') + '/v1/health';
const pythonBin =
  process.platform === 'win32'
    ? path.join(repoRoot, '.venv', 'Scripts', 'python.exe')
    : path.join(repoRoot, '.venv', 'bin', 'python');
const e2eDbPath = path.join(repoRoot, 'data', 'qora_e2e.db');

export default defineConfig({
  testDir: './tests/e2e',
  timeout: 90_000,
  expect: {
    timeout: 20_000,
  },
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: [
    {
      command: `"${pythonBin}" -m uvicorn services.api.main:app --host 127.0.0.1 --port 8000`,
      cwd: repoRoot,
      url: backendHealthURL,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: {
        ...process.env,
        QORA_DB_PATH: process.env.QORA_DB_PATH || e2eDbPath,
        QORA_STRICT_AUTH: process.env.QORA_STRICT_AUTH || 'true',
        QORA_ALLOW_DEMO_LEARNER: process.env.QORA_ALLOW_DEMO_LEARNER || 'true',
      },
    },
    {
      command: 'npm run start',
      url: baseURL,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: {
        ...process.env,
        QORA_API_URL: process.env.QORA_API_URL || 'http://127.0.0.1:8000',
      },
    },
  ],
});
