import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';

const made: { template: boolean; resized: unknown; file: string }[] = [];
vi.mock('electron', () => ({
  BrowserWindow: class {},
  app: {},
  Menu: {},
  Tray: class {},
  nativeImage: {
    createEmpty: () => ({ isEmpty: () => true }),
    createFromPath: (file: string) => {
      const img = { template: false, resized: null as unknown, file };
      made.push(img);
      return {
        isEmpty: () => !fs.existsSync(file),
        setTemplateImage: (on: boolean) => (img.template = on),
        resize: (size: unknown) => ((img.resized = size), img),
      };
    },
  },
}));

import { BOOT_PROGRESS, pickArt, settledStep, splashArt, splashCopy, splashLang, splashScript, type ArtItem } from '../../src/main/splash';
import { trayImage } from '../../src/main/tray';

const ROOT = path.resolve(import.meta.dirname, '../..');

describe('start-up window', () => {
  it('tagline and steps in the three UI languages', () => {
    expect(splashCopy('en').tagline).toBe('Your footage, ready for every platform.');
    expect(splashCopy('zh-CN').tagline).toBe('一条素材，剪好发遍每个平台。');
    expect(splashCopy('fr').tagline).toBe('Vos rushes, prêts pour chaque plateforme.');
    for (const l of ['en', 'zh-CN', 'fr'] as const) {
      for (const s of ['scan', 'engine', 'ui', 'failed', 'mismatch'] as const) expect(splashCopy(l).steps[s]).toBeTruthy();
    }
  });

  it('language: saved setting first, then the system language, else English', () => {
    expect(splashLang('zh-CN', ['en-US'])).toBe('zh-CN');
    expect(splashLang('zh', ['en-US'])).toBe('zh-CN');
    expect(splashLang('fr', ['zh-Hans-CN'])).toBe('fr');
    expect(splashLang(undefined, ['zh-Hans-CN'])).toBe('zh-CN');
    expect(splashLang(undefined, ['fr-CA'])).toBe('fr');
    expect(splashLang(undefined, ['de-DE'])).toBe('en');
    expect(splashLang(undefined, [])).toBe('en');
  });

  it('the bar only moves forward with real steps, and the version is the one passed in', () => {
    expect(BOOT_PROGRESS.scan).toBeLessThan(BOOT_PROGRESS.engine);
    expect(BOOT_PROGRESS.engine).toBeLessThan(BOOT_PROGRESS.ui);
    const js = splashScript('en', '1.2.3-local.gabc', 'engine');
    expect(js).toContain('"meta":"v1.2.3-local.gabc · Free for creators"');
    expect(js).toContain('"step":"Starting the editing engine"');
    expect(js).toContain('"p":0.45');
    expect(splashScript('en', '1.0.0', 'ui', true)).toContain('"p":1');
    expect(splashScript('en', '1.0.0', 'ui', false, { url: 'file:///x/art-02.webp', position: '70% 50%' })).toContain('"art":{"url":"file:///x/art-02.webp"');
  });

  it('engine refused for another API version (handshake) reads as its own step, other failures as failed', () => {
    expect(settledStep()).toBe('ui');
    expect(settledStep(Object.assign(new Error('engine-mismatch: ...'), { code: 'engine-mismatch' }))).toBe('mismatch');
    expect(settledStep(new Error('engine did not start in time'))).toBe('failed');
    expect(splashCopy('zh-CN').steps.mismatch).toBe('引擎与当前应用版本不一致，先打开窗口');
  });

  it('copy is JSON-encoded into the page script, never spliced as code', () => {
    const js = splashScript('en', `1"); alert(1); ("`, 'scan');
    expect(js).toContain(JSON.stringify(`v1"); alert(1); (" · Free for creators`));
  });

  it('art: art-01 on the first launch, then a random pick among the images that pass the contrast check', () => {
    const items: ArtItem[] = [
      { id: 'art-01', file: 'art-01.webp', tone: 'dark', focal: 'right', splash: true },
      { id: 'art-02', file: 'art-02.webp', tone: 'dark', focal: 'center', splash: false },
      { id: 'art-03', file: 'art-03.webp', tone: 'light', focal: 'right', splash: true },
    ];
    expect(pickArt(items, true, () => 0.99)?.id).toBe('art-01');
    expect(pickArt(items, false, () => 0)?.id).toBe('art-01');
    expect(pickArt(items, false, () => 0.99)?.id).toBe('art-03');
    expect(pickArt(items.map((i) => ({ ...i, splash: false })), false)).toBeNull();
    const dir = path.join(ROOT, 'packaging/art');
    const first = splashArt(dir, true);
    expect(first?.url).toMatch(/^file:\/\/.*\/packaging\/art\/art-01\.webp$/);
    const seen = new Set([0, 0.2, 0.4, 0.6, 0.8, 0.95].map((r) => splashArt(dir, false, () => r)?.url));
    expect(seen.size).toBeGreaterThan(3);
    expect(splashArt(path.join(ROOT, 'no-such-dir'), true)).toBeNull();
  });

  it('shared art: art-01..08 webp, native size, < 250 KB each, credited in the manifest', () => {
    const dir = path.join(ROOT, 'packaging/art');
    const m = JSON.parse(fs.readFileSync(path.join(dir, 'manifest.json'), 'utf8')) as { items: (ArtItem & { credit: string; width: number })[] };
    expect(m.items.map((i) => i.id)).toEqual(['art-01', 'art-02', 'art-03', 'art-04', 'art-05', 'art-06', 'art-07', 'art-08']);
    for (const i of m.items) {
      const b = fs.readFileSync(path.join(dir, i.file));
      expect(b.subarray(8, 12).toString()).toBe('WEBP');
      expect(b.length).toBeLessThan(250 * 1024);
      expect(i.credit).toBe('MiniMax Design, generated by the owner');
      expect(['dark', 'light']).toContain(i.tone);
    }
    expect(fs.readFileSync(path.join(ROOT, 'electron-builder.config.cjs'), 'utf8')).toContain("{ from: 'packaging/art', to: 'packaging/art' }");
  });

  it('ships the page and the Latin wordmark; no placeholder glyph outlines for 千剪', () => {
    const dir = path.join(ROOT, 'packaging/splash');
    const html = fs.readFileSync(path.join(dir, 'splash.html'), 'utf8');
    expect(html).toContain('id="art"');
    expect(html).toContain('src="wordmark-latin.svg"');
    expect(html).toMatch(/'PingFang SC'/);
    expect(html).not.toMatch(/<script/);
    expect(html).toContain("default-src 'none'");
    // 千剪 is live text in the page: the wordmark file carries only the symbol and the Latin name
    expect(fs.readFileSync(path.join(dir, 'wordmark-latin.svg'), 'utf8').match(/<path /g)?.length).toBeLessThan(12);
    const cfg = fs.readFileSync(path.join(ROOT, 'electron-builder.config.cjs'), 'utf8');
    expect(cfg).toContain("{ from: 'packaging/splash', to: 'packaging/splash' }");
  });
});

describe('menu-bar icon', () => {
  const tmpl = path.join(ROOT, 'packaging/resources/tray/trayTemplate.png');

  it('macOS: the template image (+ @2x), marked as template, not resized', () => {
    expect(fs.existsSync(tmpl)).toBe(true);
    expect(fs.existsSync(tmpl.replace('.png', '@2x.png'))).toBe(true);
    made.length = 0;
    trayImage(tmpl, 'darwin');
    expect(made[0]).toMatchObject({ template: true, resized: null });
  });

  it('elsewhere: the colour icon at tray size', () => {
    made.length = 0;
    trayImage(path.join(ROOT, 'packaging/resources/icons/256x256.png'), 'win32');
    expect(made[0]).toMatchObject({ template: false, resized: { width: 18, height: 18 } });
  });

  it('template PNGs are black + alpha only (macOS tints them)', () => {
    // the PNG header: 16 x 16 and 32 x 32
    for (const f of [tmpl, tmpl.replace('.png', '@2x.png')]) {
      const b = fs.readFileSync(f);
      expect(b.subarray(1, 4).toString()).toBe('PNG');
      expect([16, 32]).toContain(b.readUInt32BE(16));
    }
    // painted shapes are black; white appears only inside the masks that cut the gaps between cards
    const svg = fs.readFileSync(path.join(ROOT, 'packaging/brand/menubarTemplate.svg'), 'utf8').replace(/<mask[\s\S]*?<\/mask>/g, '');
    expect(svg).not.toMatch(/fill="#(?!000")[0-9a-f]{3,6}"/i);
  });
});
