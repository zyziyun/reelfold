// Runs the app with the Studio off (DESK_STUDIO=0): the pages before the Studio (2026-10 review step 7) stay
// supported behind its flag, and this spec covers them.
// Settings (ux/settings-redesign A), window hidden, mock engine, isolated profile: the sub-nav replaces the app
// sidebar (Back returns where she was), every section renders, controls apply at once and persist, demo mode is
// said once, the engine path / Python change asks for "Restart now" (the native file dialog is stubbed in main),
// downloads have their own buttons, diagnostics copy a report without secrets, and the language switch includes
// Français with no missing message in any section.
import { _electron as electron, expect, test, type ElectronApplication, type Page } from '@playwright/test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { closeApp } from './closeApp';

const VERSION: string = JSON.parse(fs.readFileSync(path.join(import.meta.dirname, '../../package.json'), 'utf8')).version;

let app: ElectronApplication;
let page: Page;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vsdesk-set-'));
let python: string;

test.describe.configure({ mode: 'serial' });

test.beforeAll(async () => {
  app = await electron.launch({
    colorScheme: null, // Follow native appearance instead of Playwright's default light emulation.
    args: [path.resolve(import.meta.dirname, '../..')],
    env: { ...process.env, DESK_ENGINE_MOCK: '1', DESK_USER_DATA: path.join(tmp, 'profile'), VSTUDIO_HOME: path.join(tmp, 'vhome'), DESK_HISTORY_WATCH: path.join(tmp, 'demos'), DESK_STUDIO: '0', DESK_HIDE_WINDOW: '1', DESK_SHARED_CACHE: path.join(tmp, 'cache'), DESK_HF_HUB: '', DESK_SKIP_FIRST_RUN: '1', VITE_DEV_SERVER_URL: '' },
  });
  page = await app.firstWindow();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForURL(/^app:\/\/desk\//);
  await page.evaluate(() => localStorage.setItem('i18n.strict', '1'));
  python = (await page.evaluate(() => window.desk.getSettings())).resolved!.python;
});

test.afterAll(async () => {
  await closeApp(app);
});

const hash = (h: string) => page.evaluate((x) => (location.hash = x), h);
const settings = () => page.evaluate(() => window.desk.getSettings());
const noMissing = async () => expect(await page.evaluate(() => document.body.innerText.match(/⟦[^⟧]+⟧|\b(?:s2|set|aiacc)\.[a-zA-Z][\w.-]+/g))).toBeNull();

test('a section column with status dots and the version; the sidebar stays', async () => {
  await hash('#/inbox');
  await expect(page.getByTestId('inbox')).toBeVisible({ timeout: 30000 });
  await page.getByTestId('nav-settings').click();
  await expect(page.getByTestId('settings-nav')).toBeVisible();
  await expect(page.getByTestId('nav-home')).toBeVisible(); // Settings opens inside the app shell, the sidebar stays
  await expect(page.getByTestId('nav-settings')).toHaveClass(/\bon\b/);
  for (const s of ['general', 'ai', 'accounts', 'advanced']) await expect(page.getByTestId(`snav-${s}`)).toBeVisible();
  await expect(page.getByTestId('settings-version')).toContainText(`Reelfold ${VERSION}`);
  await expect(page.getByTestId('snav-advanced')).toHaveAttribute('data-dot', 'warn'); // demo mode
  await expect(page.getByTestId('settings-status')).toContainText('Demo mode');
  await expect(page.getByTestId('settings-privacy')).toContainText('Your video files stay on this computer. The AI you choose gets text and a few still frames; audio leaves only if transcription runs in the cloud.');
  await expect(page.locator('.s2-page')).not.toContainText(/\/Users\/|\/private\/|\/var\/|\/tmp\//); // no raw paths
  await page.getByTestId('nav-home').click();
  await expect(page.getByTestId('home')).toBeVisible();
});

test('General applies at once and persists: theme, accent, tidy-up, experimental', async () => {
  await hash('#/settings/general');
  await page.getByTestId('theme-dark').click();
  await expect.poll(async () => (await settings()).theme).toBe('studio-dark');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'studio-dark');
  await page.getByTestId('accent-red').click();
  await expect.poll(async () => (await settings()).accent).toBe('red');
  // tidy-up and the experimental switch live in Advanced; the old 「我在帮别人做视频」 switch is gone
  await expect(page.getByTestId('tidy')).toHaveCount(0);
  await expect(page.getByTestId('agency-toggle')).toHaveCount(0);
  await hash('#/settings/advanced');
  await page.getByTestId('tidy').selectOption('30');
  await expect.poll(async () => (await settings()).cleanupDays).toBe(30);
  await expect(page.getByTestId('agency-toggle')).toHaveCount(0);
  await expect(page.getByTestId('experimental-toggle')).not.toBeChecked();
  await expect(page.getByTestId('snav-video')).toHaveCount(0); // Video generation is experimental
  await page.getByTestId('experimental-toggle').check();
  await expect.poll(async () => (await settings()).experimental).toBe(true);
  await expect(page.getByTestId('snav-video')).toBeVisible();
  // a fresh window reads the same
  await page.reload();
  await page.waitForURL(/^app:\/\/desk\//);
  await expect(page.getByTestId('experimental-toggle')).toBeChecked({ timeout: 30000 });
  await expect(page.getByTestId('tidy')).toHaveValue('30');
  await page.getByTestId('experimental-toggle').uncheck();
  await expect.poll(async () => (await settings()).experimental).toBe(false);
  await hash('#/settings/general');
  await expect(page.getByTestId('theme-dark')).toHaveAttribute('aria-checked', 'true');
  await page.getByTestId('theme-light').click();
  await page.getByTestId('accent-teal').click();
  await expect.poll(async () => (await settings()).theme).toBe('notebook-light');
});

test('Theme: light by default, Match system follows the native appearance', async () => {
  await hash('#/settings/general');
  await expect(page.getByTestId('theme-light')).toHaveAttribute('aria-checked', 'true');
  await page.getByTestId('theme-system').click();
  await expect.poll(async () => (await settings()).theme).toBe('system');
  await expect(page.locator('html')).toHaveAttribute('data-theme-pref', 'system');
  // Hidden windows throttle render ticks that dispatch media query changes.
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().forEach(w => { w.webContents.setBackgroundThrottling(false); w.showInactive(); }));
  await app.evaluate(({ nativeTheme }) => { nativeTheme.themeSource = 'dark'; });
  await expect.poll(() => app.evaluate(({ nativeTheme }) => nativeTheme.shouldUseDarkColors)).toBe(true);
  await expect.poll(() => page.evaluate(() => matchMedia('(prefers-color-scheme: dark)').matches)).toBe(true);
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'studio-dark');
  await app.evaluate(({ nativeTheme }) => { nativeTheme.themeSource = 'light'; });
  await expect.poll(() => page.evaluate(() => matchMedia('(prefers-color-scheme: dark)').matches)).toBe(false);
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'notebook-light');
  await page.getByTestId('theme-light').click();
  await expect.poll(async () => (await settings()).theme).toBe('notebook-light');
  await app.evaluate(({ nativeTheme }) => { nativeTheme.themeSource = 'system'; });
});

test('Background: rotate by default, off hides it, a picked image persists, never behind lists', async () => {
  await hash('#/settings/general');
  // the art set ships with the brand assets; without it the row is not shown at all
  test.skip((await page.getByTestId('settings-bg').count()) === 0, 'no background images in this build');
  await expect(page.getByTestId('bg-rotate')).toHaveAttribute('aria-checked', 'true');
  await hash('#/');
  await expect(page.getByTestId('home-art')).toHaveAttribute('data-art', /^art-/);
  await hash('#/projects');
  await expect(page.locator('[data-testid="art-band"], [data-testid="home-art"]')).toHaveCount(0); // not behind the list
  await hash('#/settings/general');
  await page.getByTestId('bg-off').click();
  await expect.poll(async () => (await settings()).background).toBe('off');
  await hash('#/');
  await expect(page.getByTestId('home-art')).toHaveCount(0);
  await hash('#/settings/general');
  await page.getByTestId('bg-pick').click();
  const first = page.getByTestId('settings-bg').locator('[data-testid^="bg-art-"]').nth(1);
  const id = ((await first.getAttribute('data-testid')) ?? '').replace(/^bg-/, '');
  await first.click();
  await expect.poll(async () => (await settings()).background).toBe(id);
  await page.reload();
  await page.waitForURL(/^app:\/\/desk\//);
  await hash('#/');
  await expect(page.getByTestId('home-art')).toHaveAttribute('data-art', id, { timeout: 30000 });
  await page.evaluate(() => window.desk.setSettings({ background: 'rotate' }));
});

test('Publishing lists the accounts with their state; Sign in goes to the built-in browser page', async () => {
  await page.evaluate(() => window.desk.publish.addAccount('douyin', 'main'));
  await hash('#/settings/accounts');
  await expect(page.getByTestId('settings-channel')).toHaveCount(1);
  await expect(page.getByTestId('settings-channel').getByTestId('channel-state')).toHaveAttribute('data-state', 'out'); // no session cookie
  await expect(page.getByTestId('open-channels')).toHaveAttribute('href', '#/publish/accounts');
});

test('Advanced: collapsed sections, engine in words, Python change -> Restart now', async () => {
  await hash('#/settings/advanced');
  await expect(page.getByTestId('settings-engine')).toHaveCount(0); // collapsed
  await page.getByTestId('adv-engine').locator('button').first().click();
  await expect(page.getByTestId('demo-warning')).toBeVisible();
  await expect(page.getByTestId('engine-words')).not.toContainText('/');
  await expect(page.getByTestId('restart-bar')).toHaveCount(0);
  await app.evaluate(({ dialog }, p) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [p] })) as typeof dialog.showOpenDialog;
  }, python);
  await page.getByTestId('change-python').click();
  await expect(page.getByTestId('restart-bar')).toContainText('You changed the Python');
  expect((await settings()).python).toBe(python);
  // still there after switching sections (nothing restarted under her)
  await page.getByTestId('snav-general').click();
  await page.getByTestId('snav-advanced').click();
  await expect(page.getByTestId('restart-bar')).toBeVisible();
  const before = await page.evaluate(async () => (await window.desk.engineInfo()).token);
  // A failed restart must stay actionable without an unhandled rejection.
  const pageErrors: string[] = [];
  const onPageError = (error: Error) => pageErrors.push(error.message);
  page.on('pageerror', onPageError);
  const removedPython = path.join(tmp, 'missing-python');
  fs.writeFileSync(removedPython, 'temporary test executable');
  await page.evaluate((p) => window.desk.setSettings({ python: p }), removedPython);
  fs.unlinkSync(removedPython); // Removed after selection, before restart.
  await page.getByTestId('restart-now').click();
  await expect(page.getByTestId('restart-error')).toContainText('The engine could not restart');
  await expect(page.getByTestId('restart-error').locator('details')).not.toHaveAttribute('open');
  await page.getByTestId('restart-error').locator('summary').click();
  await expect(page.getByTestId('restart-error')).toContainText('cannot start');
  await page.getByTestId('restart-error').locator('summary').click();
  await page.screenshot({ path: path.join(tmp, 'restart-error.png') });
  await expect(page.getByTestId('restart-now')).toBeEnabled();
  await expect(page.getByTestId('restart-bar')).toBeVisible();
  await page.evaluate((p) => window.desk.setSettings({ python: p }), python);
  await page.getByTestId('restart-now').click();
  await expect.poll(async () => page.evaluate(async () => (await window.desk.engineInfo()).token).catch(() => before), { timeout: 30000 }).not.toBe(before);
  await page.waitForURL(/^app:\/\/desk\//);
  await expect(page.getByTestId('settings-advanced')).toBeVisible({ timeout: 30000 });
  await expect(page.getByTestId('restart-bar')).toHaveCount(0);
  expect(pageErrors).toEqual([]);
  page.off('pageerror', onPageError);
});

test('Advanced: downloads per row, diagnostics report has no secrets', async () => {
  await hash('#/settings/advanced');
  await page.getByTestId('adv-downloads').locator('button').first().click();
  await expect(page.getByTestId('assets-card')).toBeVisible();
  await expect(page.getByTestId('assets-card').locator('input[type="checkbox"]')).toHaveCount(0); // no tick-then-download
  await page.getByTestId('adv-diag').locator('button').first().click();
  await page.getByTestId('diag-copy').click();
  const report = await app.evaluate(({ clipboard }) => clipboard.readText());
  expect(report).toContain(`Reelfold ${VERSION}`);
  expect(report).toMatch(/Engine: mock/);
  expect(report).not.toMatch(/\btoken\b|Bearer|\bsk-[A-Za-z0-9]{8}/i);
});

test('AI: the current AI, the fallback sentence, per-job page, keys and local sheets', async () => {
  await hash('#/settings/ai');
  await expect(page.getByTestId('ai-accounts')).toBeVisible();
  await expect(page.getByTestId('ai-switch')).toBeVisible();
  await expect(page.getByTestId('ai-fallback-sentence')).toBeVisible();
  await page.getByTestId('ai-perjob').click();
  await expect(page).toHaveURL(/#\/settings\/ai\/jobs$/);
  await expect(page.getByTestId('ai-routes')).toBeVisible();
  await page.getByTestId('ai-jobs-back').click();
  await page.getByTestId('ai-add-key').click();
  await expect(page.getByTestId('ai-keys-sheet')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.getByTestId('ai-local-setup').click();
  await expect(page.getByTestId('ai-local-sheet')).toBeVisible();
  await page.keyboard.press('Escape');
});

for (const lang of ['zh-CN', 'fr', 'en'] as const) {
  test(`language ${lang}: switched from General, every section has its messages`, async () => {
    await hash('#/settings/general');
    await page.getByTestId(`lang-${lang}`).click();
    await expect.poll(async () => (await settings()).lang).toBe(lang);
    await expect(page.locator('html')).toHaveAttribute('lang', lang === 'zh-CN' ? 'zh-CN' : lang);
    for (const s of ['general', 'ai', 'ai/jobs', 'accounts', 'advanced']) {
      await hash(`#/settings/${s}`);
      await page.waitForTimeout(400);
      await noMissing();
    }
    if (lang === 'zh-CN') {
      await hash('#/settings/general');
      await expect(page.getByTestId('settings-privacy')).toContainText('视频文件留在本机。你选的 AI 会收到文字和少量静帧');
      await expect(page.getByTestId('settings-nav')).toContainText('通用');
    }
    if (lang === 'fr') {
      await hash('#/settings/general');
      await expect(page.getByTestId('settings-nav')).toContainText('Général');
      await expect(page.getByTestId('lang-fr')).toHaveAttribute('aria-checked', 'true');
    }
  });
}

test('scheduled API posting switch reflects saved state after failure or success', async () => {
  await hash('#/settings/general');
  await expect(page.getByTestId('api-youtube-auto')).toHaveCount(0);
  await app.evaluate(({ ipcMain }) => {
    const state = { id: 'youtube', availability: 'available', platforms: ['youtube'], scopes: [],
      hasClient: true, connected: true, connectedAt: null, auto: false, keychain: true,
      yt: { source: 'own', hasClient: true, builtin: false, ownClientId: 'test.apps.googleusercontent.com', accounts: [] } };
    const g = globalThis as unknown as { finishAuto?: (success: boolean) => void };
    ipcMain.removeHandler('publish:apiStatus');
    ipcMain.handle('publish:apiStatus', () => [state]);
    ipcMain.removeHandler('publish:apiAuto');
    ipcMain.handle('publish:apiAuto', (_e, { auto }: { auto: boolean }) => new Promise((resolve, reject) => {
      g.finishAuto = success => {
        if (!success) return reject(new Error('Could not save scheduled posting'));
        state.auto = auto;
        resolve([state]);
      };
    }));
  });
  await hash('#/settings/accounts');
  const toggle = page.getByTestId('api-youtube-auto');
  await expect(toggle).not.toBeChecked();
  await toggle.click();
  await expect(toggle).toBeDisabled();
  await expect(toggle).not.toBeChecked();
  const finish = (success: boolean) => app.evaluate((_electron, ok) => {
    (globalThis as unknown as { finishAuto: (v: boolean) => void }).finishAuto(ok);
  }, success);
  await finish(false);
  await expect(toggle).toBeEnabled();
  await expect(toggle).not.toBeChecked();
  await expect(page.getByText('Could not save scheduled posting', { exact: false })).toBeVisible();
  await toggle.click();
  await expect(toggle).toBeDisabled();
  await finish(true);
  await expect(toggle).toBeEnabled();
  await expect(toggle).toBeChecked();
  await toggle.click();
  await expect(toggle).toBeDisabled();
  await expect(toggle).toBeChecked();
  await finish(false);
  await expect(toggle).toBeEnabled();
  await expect(toggle).toBeChecked();
});

test('compact settings keeps named links, keyboard focus and the selected section', async () => {
  await page.setViewportSize({ width: 1024, height: 680 });
  await hash('#/settings/general');
  const nav = page.getByTestId('settings-nav');
  await expect(nav.getByRole('group')).toHaveCount(3);
  await expect(page.getByTestId('nav-settings')).toHaveAccessibleName('Settings');
  await expect(page.getByTestId('snav-general')).toHaveAttribute('aria-current', 'page');
  const toggle = page.getByTestId('sr-menu');
  await toggle.press('Enter');
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect(toggle).toBeFocused();
  await toggle.press('Enter');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(toggle).toBeFocused();
  await page.getByTestId('theme-light').press('ArrowRight');
  await expect(page.getByTestId('theme-dark')).toHaveAttribute('aria-checked', 'true');
  await page.getByTestId('theme-dark').press('ArrowLeft');
  await expect(page.getByTestId('theme-light')).toHaveAttribute('aria-checked', 'true');
  await page.getByTestId('snav-voice').click();
  await expect(page.getByTestId('snav-voice')).toHaveAttribute('aria-current', 'page');
  for (const selector of ['.side', '.s2-nav', '.s2-main .scroll']) {
    expect(await page.locator(selector).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  }
});

test('at high zoom the settings directory opens above the content and returns focus', async () => {
  await page.setViewportSize({ width: 680, height: 450 });
  await hash('#/settings/general');
  const menu = page.locator('.s2-menu');
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await menu.press('Enter');
  await expect(page.getByTestId('settings-nav')).toBeVisible();
  await page.getByTestId('snav-voice').press('Escape');
  await expect(menu).toBeFocused();
  await menu.press('Enter');
  await page.getByTestId('snav-advanced').press('Enter');
  await expect(page.getByTestId('settings-advanced')).toBeVisible();
  await expect(menu).toBeFocused();
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(menu).toBeHidden();
  await expect(page.getByTestId('snav-advanced')).toHaveAttribute('aria-current', 'page');
});
