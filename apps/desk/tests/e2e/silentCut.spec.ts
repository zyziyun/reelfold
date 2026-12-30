// Real sidecar, isolated Studio, no audio stream or transcript.
import { _electron as electron, expect, test } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { closeApp } from './closeApp';

test('select a range on silent footage in Trim, cut, reopen and undo', async () => {
  test.setTimeout(90000);
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'desk-silent-cut-'));
  const watch = path.join(tmp, 'watch');
  const work = path.join(watch, 'story');
  fs.mkdirSync(path.join(work, 'final'), { recursive: true });
  fs.writeFileSync(path.join(work, 'REPORT.md'), '# Story\n');
  execFileSync('ffmpeg', ['-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=480x270:rate=10:duration=25', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', path.join(work, 'final', 'Story.mp4')]);
  const app = await electron.launch({
    args: [path.resolve(import.meta.dirname, '../..')],
    env: { ...process.env, DESK_USER_DATA: path.join(tmp, 'profile'), VSTUDIO_HOME: path.join(tmp, 'vhome'), DESK_HISTORY_WATCH: watch, DESK_STUDIO: '1', DESK_HIDE_WINDOW: '1', DESK_SHARED_CACHE: path.join(tmp, 'cache'), DESK_HF_HUB: '', DESK_SKIP_FIRST_RUN: '1', VITE_DEV_SERVER_URL: '' },
  });
  try {
    const page = await app.firstWindow();
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForURL(/^app:\/\/desk\//);
    const byId = (id: string) => page.getByTestId(id);
    const api = (url: string) => page.evaluate(async (u) => {
      const i = await window.desk.engineInfo();
      return (await fetch(i.baseUrl + u, { headers: { Authorization: 'Bearer ' + i.token } })).json();
    }, url);
    await expect.poll(async () => (await api('/api/history')).items.length, { timeout: 30000 }).toBe(1);
    const id = (await api('/api/history')).items[0].id;
    const clip = encodeURIComponent((await api('/api/outputs/' + id)).clips[0].id);
    const endpoint = '/api/outputs/' + id + '/' + clip;
    const cuts = async () => (await api(endpoint)).cuts;
    await page.evaluate(h => location.hash = h, '#/p/' + id + '/clip/' + clip);
    await byId('toggle-precise').click();
    await byId('etab-trim').click();
    await byId('tab-timeline').click();
    const film = byId('tl-film');
    await expect(film).toBeVisible();
    await expect(film).toHaveAttribute('data-ready', '1', { timeout: 30000 });
    await expect(byId('trim-panel')).toContainText(/I.*O/);
    await expect(byId('cut-selection')).toBeDisabled();
    // Wait for ResizeObserver to replace the initial fallback width after each mount.
    const fitScale = async () => {
      const view = byId('tl-view');
      await expect.poll(() => view.evaluate(el => Math.abs(el.clientWidth - Number(el.dataset.pps) * 25))).toBeLessThan(1);
      return Number(await view.getAttribute('data-pps'));
    };
    const pps = await fitScale();
    const box = (await film.boundingBox())!;
    // Start the drag right on the playhead. Only its knob should intercept the pointer.
    await film.click({ position: { x: 10 * pps, y: 10 } });
    await expect(byId('cut-selection')).toBeDisabled();
    await page.mouse.move(box.x + 10 * pps, box.y + 10);
    await page.mouse.down();
    await page.mouse.move(box.x + 5 * pps, box.y + 10, { steps: 5 });
    await expect(byId('tl-selection')).toBeVisible();
    await page.mouse.move(box.x + 10 * pps, box.y + 10);
    await expect(byId('cut-selection')).toBeDisabled();
    await page.mouse.move(box.x + 5 * pps, box.y + 10, { steps: 10 });
    await page.mouse.up();
    await expect(byId('tl-selection')).toBeVisible();
    await byId('cut-selection').click();
    await expect(byId('edit-step')).toHaveCount(1);
    await expect(byId('cut-selection')).toBeDisabled();
    // A fresh render is five seconds shorter. Reopening Trim must use the source clock.
    await page.evaluate(async (url) => {
      const i = await window.desk.engineInfo();
      const response = await fetch(i.baseUrl + url + '/render', {
        method: 'POST', headers: { Authorization: 'Bearer ' + i.token, 'Content-Type': 'application/json' },
        body: JSON.stringify({ quality: 'final', targets: 'primary' }),
      });
      if (!response.ok) throw new Error(await response.text());
    }, endpoint);
    expect((await api(endpoint)).renders.some((r: { fresh: boolean }) => r.fresh)).toBe(true);
    await page.reload();
    await expect(byId('editor-undo')).toBeEnabled();
    const saved = await cuts();
    expect(saved).toHaveLength(1);
    expect(Math.abs(saved[0].start - 5)).toBeLessThan(0.1);
    expect(Math.abs(saved[0].end - 10)).toBeLessThan(0.1);
    await expect(byId('trim-panel')).toBeVisible();
    const video = byId('player-video').first();
    await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(25, 1);
    await byId('etab-effects').click();
    await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(20, 0);
    await page.keyboard.press('i');
    await byId('etab-trim').click();
    await expect(byId('cut-selection')).toBeDisabled();
    await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(25, 1);
    const scale = await fitScale();
    for (const [time, key] of [[15, 'i'], [17, 'o']] as const) {
      await film.click({ position: { x: time * scale, y: 10 } });
      await expect.poll(async () => Math.abs(await video.evaluate((v: HTMLVideoElement) => v.currentTime) - time)).toBeLessThan(0.1);
      await page.keyboard.press(key);
    }
    await byId('cut-selection').click();
    await expect.poll(cuts).toHaveLength(2);
    const second = (await cuts())[1];
    expect(Math.abs(second.start - 15)).toBeLessThan(0.1);
    expect(Math.abs(second.end - 17)).toBeLessThan(0.1);
    await byId('editor-undo').click();
    await expect.poll(cuts).toEqual(saved);
    await byId('editor-undo').click();
    await expect.poll(cuts).toEqual([]);
  } finally {
    await closeApp(app);
  }
});
