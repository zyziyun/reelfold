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
    env: { ...process.env, DESK_ENGINE_MOCK: '1', DESK_MOCK_STEP: '0.01', DESK_USER_DATA: path.join(tmp, 'profile'), VSTUDIO_HOME: path.join(tmp, 'vhome'), DESK_HISTORY_WATCH: '', DESK_CREATE: '0', DESK_STUDIO: '0', DESK_HIDE_WINDOW: '1', DESK_SHARED_CACHE: path.join(tmp, 'cache'), DESK_HF_HUB: '', VITE_DEV_SERVER_URL: '' },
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

test('first open: setup card (look, language, platforms), guided tour, finish', async () => {
  await expect(page.getByTestId('first-run')).toBeVisible({ timeout: 30000 });
  await expect(page.getByTestId('fr-brand')).toBeVisible();
  // no engine / port / token words, one primary per step
  await expect(page.getByTestId('first-run')).not.toContainText(/\b(token|port|engine)\b|127\.0\.0\.1|引擎|persona/i);
  await expect(page.locator('[data-testid="first-run"] .btn.primary')).toHaveCount(1);
  // light by default; the look applies at once
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'notebook-light');
  await page.getByTestId('fr-theme-dark').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'studio-dark');
  await page.getByTestId('fr-theme-light').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'notebook-light');
  // AI moved to Settings: no keys or sign-in on the first screen
  await expect(page.getByTestId('keys-card')).toHaveCount(0);
  await expect(page.getByTestId('fr-ai-link')).toBeVisible();
  const keyStatus = await page.evaluate(() => window.desk.secrets.status());
  // + the Create page's video services (MiniMax, Gemini / Veo, Ark, the Kling MCP token)
  expect(Object.keys(keyStatus.keys).sort()).toEqual(['anthropic', 'ark', 'deepseek', 'gemini', 'glm', 'hedra', 'kimi', 'kling', 'minimax', 'openai', 'openrouter', 'qwen']);
  // English UI: TikTok + YouTube Shorts are pre-picked; add Bilibili
  await page.getByTestId('fr-platforms').getByRole('button', { name: /Bilibili/ }).click();
  await page.getByTestId('fr-next').click(); // -> tour
  // coach marks over the real UI, keyboard works, Back goes back
  await expect(page.getByTestId('tour-coach')).toHaveAttribute('data-mark', 'review');
  await page.keyboard.press('ArrowRight');
  await expect(page.getByTestId('tour-coach')).toHaveAttribute('data-mark', 'edit');
  await page.getByTestId('fr-back').click();
  await expect(page.getByTestId('tour-coach')).toHaveAttribute('data-mark', 'review');
  for (let i = 0; i < 5; i++) await page.getByTestId('fr-next').click(); // finish
  await expect(page.getByTestId('first-run')).toHaveCount(0);
  const s = await page.evaluate(() => window.desk.getSettings());
  expect(s.firstRunDone).toBe(true);
  expect(s.theme).toBe('notebook-light');
  expect(s.defaultPlatforms).toContain('tiktok');
  expect(s.defaultPlatforms).toContain('bilibili');
});

test('the tour opens again from Settings, and Esc closes it without touching the setup', async () => {
  await page.evaluate(() => (location.hash = '#/settings/general'));
  const platforms = await page.evaluate(async () => (await window.desk.getSettings()).defaultPlatforms);
  await page.getByTestId('sr-menu').click();
  await page.getByTestId('settings-tour').click();
  await expect(page.getByTestId('first-run')).toBeVisible({ timeout: 15000 });
  await expect(page.getByTestId('tour-coach')).toHaveAttribute('data-mark', 'review');
  await expect(page.getByTestId('sr-menu')).toHaveAttribute('aria-expanded', 'true');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('sr-menu')).toHaveAttribute('aria-expanded', 'false');
  await page.getByTestId('sr-menu').click();
  expect(await page.evaluate(async () => (await window.desk.getSettings()).defaultPlatforms)).toEqual(platforms);
  await expect(page.getByTestId('first-run')).toHaveCount(0);
  expect((await page.evaluate(() => window.desk.getSettings())).firstRunDone).toBe(true);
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
