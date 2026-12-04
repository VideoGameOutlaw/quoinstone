import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: 'test',
  testMatch: /.*\.spec\.ts/,
  timeout: 60_000,
  workers: 1,
  use: {
    baseURL: 'http://127.0.0.1:4180/',
    launchOptions: { args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] },
  },
  webServer: { command: 'node tools/serve.mjs dist 4180', url: 'http://127.0.0.1:4180/', reuseExistingServer: false },
});
