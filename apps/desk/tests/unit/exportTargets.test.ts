// The export card's platforms and what an export writes (dogfood 2026-12-08: a clip made for YouTube Shorts +
// TikTok opened the card with Douyin ticked; exporting its existing 9:16 version asked to make one).
import { describe, expect, it } from 'vitest';
import type { ClipFile } from '../../src/shared/v04';
import { currentOriginal, defaultExportTargets, exportTarget, hasShape, primaryTarget } from '../../src/renderer/src/lib/exportTargets';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { exportName, saveExportCopy } from '../../src/main/exportCopy';

const f = (aspect: '9:16' | '16:9' | '3:4', platform?: string, path = `/p/${aspect}.mp4`): ClipFile => ({ path, aspect, platform }) as ClipFile;
const doc = (files: ClipFile[], extra: Record<string, unknown> = {}) => ({ files, exports: [], ...extra }) as Parameters<typeof defaultExportTargets>[0];

describe('exportTargets', () => {
  it('maps the clip platform names to export targets', () => {
    expect(exportTarget('youtube-shorts')).toBe('youtube-shorts:vertical');
    expect(exportTarget('youtube:vertical')).toBe('youtube-shorts:vertical');
    expect(exportTarget('tiktok')).toBe('tiktok:vertical');
    expect(exportTarget('youtube')).toBe('youtube:horizontal');
    expect(exportTarget('nowhere')).toBeNull();
  });

  it('ticks the platforms she posts to, international first, never Douyin by default', () => {
    const d = doc([f('16:9', 'youtube'), f('9:16', 'tiktok')], { targets: ['tiktok:vertical', 'youtube-shorts:vertical'] });
    expect(defaultExportTargets(d)).toEqual(['youtube-shorts:vertical', 'tiktok:vertical']);
    expect(defaultExportTargets(d, ['youtube'])).toEqual(['youtube:horizontal']);
    expect(defaultExportTargets(doc([f('9:16')]))).toEqual(['tiktok:vertical']);
    expect(primaryTarget(doc([f('3:4')]))).toBe('xiaohongshu:vertical');
  });

  it('knows a shape the clip already has, as a file or an export', () => {
    const d = doc([f('16:9', 'youtube'), f('9:16', 'tiktok')]);
    expect(hasShape(d, '9:16')).toBe(true);
    expect(hasShape(d, '3:4')).toBe(false);
    expect(hasShape(doc([f('16:9')], { exports: [{ target: 'xiaohongshu:vertical' }] }), '3:4')).toBe(true);
  });

  it('exports an unedited version as it is, and renders once it was edited', () => {
    const files = [f('16:9', 'youtube'), f('9:16', 'tiktok')];
    expect(currentOriginal(doc(files), 'tiktok:vertical')?.path).toBe('/p/9:16.mp4');
    expect(currentOriginal(doc(files), 'youtube-shorts:vertical')?.path).toBe('/p/9:16.mp4');
    expect(currentOriginal(doc(files, { undo: 1 }), 'tiktok:vertical')).toBeNull();
    expect(currentOriginal(doc(files, { renders: [{ fresh: true }] }), 'tiktok:vertical')).toBeNull();
    expect(currentOriginal(doc(files), 'xiaohongshu:vertical')).toBeNull();
  });

  it('names the saved copy so every OS takes it', () => {
    expect(exportName('Golden hour: TikTok 9:16')).toBe('Golden hour - TikTok 9x16');
    expect(exportName('a/b\\c?')).toBe('a - b - c');
    expect(exportName('...')).toBe('Reelfold export');
    expect(exportName('x'.repeat(300)).length).toBe(120);
  });

  it('keeps split files together without overwriting either destination', async () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'pair-'));
    const file = (name: string) => path.join(root, name);
    try {
      fs.writeFileSync(file('take.mp4'), 'v');
      await expect(saveExportCopy(file('take.mp4'), root, 'Out', true)).rejects.toThrow();
      fs.writeFileSync(file('take.m4a'), 'a');
      fs.writeFileSync(file('Out.m4a'), 'existing');
      fs.writeFileSync(file('Out (2).mp4'), 'existing');
      expect(await saveExportCopy(file('take.mp4'), root, 'Out', true)).toBe(file('Out (3).mp4'));
      expect(fs.readFileSync(file('Out (3).m4a'), 'utf8')).toBe('a');
      expect(fs.readFileSync(file('Out.m4a'), 'utf8')).toBe('existing');
      expect(fs.readFileSync(file('Out (2).mp4'), 'utf8')).toBe('existing');
      expect(fs.existsSync(file('Out.mp4'))).toBe(false);
      expect(fs.existsSync(file('Out (2).m4a'))).toBe(false);
    } finally {
      fs.rmSync(root, { recursive: true, force: true });
    }
  });

  it('copies a render into her folder, never over a file, and only a video / cover / caption file', async () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'xe-'));
    const src = path.join(root, 'tiktok-vertical.final.mp4');
    fs.writeFileSync(src, 'v');
    const out = path.join(root, 'out');
    fs.mkdirSync(out);
    expect(await saveExportCopy(src, out, 'Clip: TikTok 9:16')).toBe(path.join(out, 'Clip - TikTok 9x16.mp4'));
    expect(await saveExportCopy(src, out, 'Clip: TikTok 9:16')).toBe(path.join(out, 'Clip - TikTok 9x16 (2).mp4'));
    const bad = path.join(root, 'x.sh');
    fs.writeFileSync(bad, 'x');
    await expect(saveExportCopy(bad, out, 'x')).rejects.toThrow();
    await expect(saveExportCopy(src, path.join(root, 'gone'), 'x')).rejects.toThrow('the folder is gone');
  });
});
