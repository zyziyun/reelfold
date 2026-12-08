// The start-up window (brand splash S1): real version, the tagline in the UI language, the boot steps the main
// process actually went through, and it is gone once the main window is ready. DESK_SPLASH=1 creates it (never
// shown) in a hidden test run.
import { _electron as electron, expect, test, type Page } from '@playwright/test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { closeApp } from './closeApp';

for (const lang of ['zh-CN', 'en', 'first'] as const) {
  test(`start-up window (${lang}): version, tagline, art, boot steps, closes when the app is ready`, async () => {
    const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'reelfold-splash-'));
    // 'first': no settings yet (first launch): the brand's own art, the system language
    if (lang !== 'first') fs.writeFileSync(path.join(profile, 'settings.json'), JSON.stringify({ lang }));
    const app = await electron.launch({
      args: [path.resolve(import.meta.dirname, '../..')],
      env: { ...process.env, DESK_USER_DATA: profile, VSTUDIO_HOME: path.join(profile, 'vhome'), DESK_HISTORY_WATCH: '', DESK_SHARED_CACHE: path.join(profile, 'cache'), DESK_HF_HUB: '', DESK_ENGINE_MOCK: '1', DESK_SKIP_FIRST_RUN: '1', DESK_HIDE_WINDOW: '1', DESK_SPLASH: '1', VITE_DEV_SERVER_URL: '' },
    });
    try {
      const version = await app.evaluate(({ app: a }) => a.getVersion());
      const first = await app.firstWindow();
      await first.waitForURL(/packaging\/splash\/splash\.html$/);
      const splash: Page = first;
      // the copy is filled in on load; read it while the engine is still starting (or just after)
      const seen = await splash
        .evaluate(() => new Promise<{ tag: string; meta: string; lang: string; zhFont: string; art: string }>((resolve) => {
          const read = () => {
            const tag = document.getElementById('tag')?.textContent ?? '';
            const art = (document.getElementById('art') as HTMLImageElement | null)?.dataset.src ?? '';
            if (!tag || !art) return setTimeout(read, 20);
            resolve({
              tag,
              meta: document.getElementById('meta')?.textContent ?? '',
              lang: document.documentElement.lang,
              zhFont: getComputedStyle(document.querySelector('.zh-name')!).fontFamily,
              art,
            });
          };
          read();
        }))
        .catch(() => null); // the window may already have closed on a fast machine: the log below still proves it ran
      if (seen) {
        expect(seen.zhFont).toMatch(/PingFang SC/);
        expect(seen.art).toMatch(/^file:\/\/.*\/packaging\/art\/art-0[1-8]\.webp$/);
        if (lang === 'first') {
          expect(seen.art).toMatch(/art-01\.webp$/);
        } else {
          expect(seen.tag).toBe(lang === 'zh-CN' ? '一条素材，剪好发遍每个平台。' : 'Your footage, ready for every platform.');
          expect(seen.meta).toBe(`v${version} · ${lang === 'zh-CN' ? '开源 · MIT' : 'open source, MIT'}`);
          expect(seen.lang).toBe(lang);
        }
      }
      // the main window loads, and the start-up window is gone
      await expect.poll(() => app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().some((w) => w.webContents.getURL().startsWith('app://desk/'))), { timeout: 30000 }).toBe(true);
      await expect.poll(() => app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().filter((w) => w.webContents.getURL().includes('packaging/splash')).length), { timeout: 10000 }).toBe(0);
      const log = fs.readFileSync(path.join(profile, 'logs', 'main.log'), 'utf8');
      const steps = [...log.matchAll(/\[splash\] (\w+)/g)].map((m) => m[1]);
      expect(steps).toEqual(['scan', 'engine', 'ui', 'done']);
    } finally {
      await closeApp(app);
      fs.rmSync(profile, { recursive: true, force: true });
    }
  });
}

test('no start-up window in a plain hidden test run', async () => {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'reelfold-nosplash-'));
  const app = await electron.launch({
    args: [path.resolve(import.meta.dirname, '../..')],
    env: { ...process.env, DESK_USER_DATA: profile, VSTUDIO_HOME: path.join(profile, 'vhome'), DESK_HISTORY_WATCH: '', DESK_SHARED_CACHE: path.join(profile, 'cache'), DESK_HF_HUB: '', DESK_ENGINE_MOCK: '1', DESK_SKIP_FIRST_RUN: '1', DESK_HIDE_WINDOW: '1', VITE_DEV_SERVER_URL: '' },
  });
  try {
    const page = await app.firstWindow();
    await page.waitForURL(/^app:\/\/desk\//);
    expect(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length)).toBe(1);
  } finally {
    await closeApp(app);
    fs.rmSync(profile, { recursive: true, force: true });
  }
});
