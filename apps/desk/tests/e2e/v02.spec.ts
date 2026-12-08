// Runs the app with the Studio off (DESK_STUDIO=0): the pages before the Studio (2026-10 review step 7) stay
// supported behind its flag, and this spec covers them.
// v0.2 paths in mock mode (no keys, no network): the first-run wizard, and the links of the retired agency / batch
// pages (clients, the new-batch form, board / review / job / deliver, metrics) landing on the pages that replaced
// them. Native dialogs are stubbed in the main process.
import { _electron as electron, expect, test, type ElectronApplication, type Page } from '@playwright/test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { closeApp } from './closeApp';

let app: ElectronApplication;
let page: Page;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vsdesk-v02-'));
const recording = path.join(tmp, 'raw-lecture.mp4');
const csvOut = path.join(tmp, 'weekly_metrics.csv');

test.describe.configure({ mode: 'serial' });

test.beforeAll(async () => {
  fs.writeFileSync(recording, 'not really a video');
  app = await electron.launch({
    args: [path.resolve(import.meta.dirname, '../..')],
    env: { ...process.env, DESK_ENGINE_MOCK: '1', DESK_MOCK_STEP: '0.01', DESK_USER_DATA: path.join(tmp, 'profile'), VSTUDIO_HOME: path.join(tmp, 'vhome'), DESK_HISTORY_WATCH: '', DESK_STUDIO: '0', DESK_HIDE_WINDOW: '1', DESK_SHARED_CACHE: path.join(tmp, 'cache'), DESK_HF_HUB: '', VITE_DEV_SERVER_URL: '' },
  });
  page = await app.firstWindow();
  await page.waitForURL(/^app:\/\/desk\//);
  await app.evaluate(
    ({ dialog }, files) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [files.recording] })) as typeof dialog.showOpenDialog;
      dialog.showSaveDialog = (async () => ({ canceled: false, filePath: files.csvOut })) as typeof dialog.showSaveDialog;
    },
    { recording, csvOut },
  );
});

test.afterAll(async () => {
  await closeApp(app);
});

test('first-run wizard: brand, AI (subscriptions first, keys folded), default platforms, finish', async () => {
  await expect(page.getByTestId('first-run')).toBeVisible({ timeout: 30000 });
  await expect(page.getByTestId('fr-brand')).toBeVisible();
  // no engine / port / token words, one primary per step
  await expect(page.getByTestId('first-run')).not.toContainText(/\b(token|port|engine)\b|127\.0\.0\.1|引擎|persona/i);
  await expect(page.locator('[data-testid="first-run"] .btn.primary')).toHaveCount(1);
  await page.getByTestId('fr-next').click(); // welcome -> AI
  await expect(page.getByTestId('fr-ai')).toBeVisible();
  await expect(page.getByTestId('fr-sub-claude-code')).toBeVisible();
  await expect(page.getByTestId('fr-sub-codex')).toBeVisible();
  await expect(page.getByTestId('keys-card')).toBeHidden(); // API keys are the second choice, folded
  await page.locator('.fr-keys summary').click();
  await expect(page.getByTestId('keys-card')).toBeVisible();
  await expect(page.getByTestId('keys-card')).toContainText(/API keys|API 密钥/);
  await expect(page.getByTestId('keys-card')).not.toContainText(/Keyboard shortcuts|快捷键/);
  await expect(page.locator('[data-testid="first-run"] .btn.primary')).toHaveCount(1);
  const keyStatus = await page.evaluate(() => window.desk.secrets.status());
  // + the Create page's video services (MiniMax, Gemini / Veo, Ark, the Kling MCP token)
  expect(Object.keys(keyStatus.keys).sort()).toEqual(['anthropic', 'ark', 'deepseek', 'gemini', 'glm', 'hedra', 'kimi', 'kling', 'minimax', 'openai', 'openrouter', 'qwen']);
  await page.getByTestId('fr-next').click(); // -> platforms (no downloads step on a dev checkout)
  // English UI: TikTok + YouTube Shorts are pre-picked; add Bilibili
  await page.getByRole('button', { name: /Bilibili/ }).click();
  await page.getByTestId('fr-next').click(); // finish
  await expect(page.getByTestId('first-run')).toHaveCount(0);
  const s = await page.evaluate(() => window.desk.getSettings());
  expect(s.firstRunDone).toBe(true);
  expect(s.defaultPlatforms).toContain('tiktok');
  expect(s.defaultPlatforms).toContain('bilibili');
});

test('the retired agency and batch pages: old links land on Home, Your numbers or the project', async () => {
  await page.evaluate(() => (location.hash = '#/clients'));
  await expect(page.getByTestId('home')).toBeVisible({ timeout: 30000 });
  await page.evaluate(() => (location.hash = '#/new/recording'));
  await expect(page.getByTestId('home')).toBeVisible();
  await page.evaluate(() => (location.hash = '#/metrics'));
  await expect(page.getByTestId('numbers')).toBeVisible();
  await expect(page.getByTestId('numbers-empty')).toBeVisible(); // a fresh profile has no ledger yet
  await page.evaluate(() => (location.hash = '#/b/0123456789ab/board'));
  await expect.poll(() => page.evaluate(() => location.hash)).toBe('#/b/0123456789ab/board');
  await expect(page.locator('.lane')).toHaveCount(0);
  await expect(page.getByTestId('nav-numbers')).toBeVisible();
  await expect(page.getByTestId('agency-toggle')).toHaveCount(0);
});
