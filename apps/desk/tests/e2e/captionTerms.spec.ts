import { _electron as electron, expect, test, type ElectronApplication, type Page } from '@playwright/test';
import { closeApp } from './closeApp';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

let app: ElectronApplication;
let page: Page;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vsdesk-terms-'));
const watch = path.join(tmp, 'demos');
const work = path.join(watch, 'week12');
const CLIPS = ['A_hook', 'B_story', 'C_control'];
const SHOTS = process.env.SHARE_SHOTS ?? '';
const shot = async (p: Page, name: string) => {
  if (SHOTS) await p.screenshot({ path: path.join(SHOTS, `${name}.png`) });
};

test.beforeAll(async () => {
  const fin = path.join(work, 'final');
  fs.mkdirSync(fin, { recursive: true });
  let md = '# Post copy\n\n';
  for (const [i, n] of CLIPS.entries()) {
    execFileSync('ffmpeg', ['-v', 'error', '-y', '-f', 'lavfi', '-i', `testsrc2=size=360x480:rate=25:duration=2`, '-f', 'lavfi', '-i', `sine=frequency=${440 + i * 220}:duration=2`, '-shortest', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', path.join(fin, `${n}.mp4`)]);
    execFileSync('ffmpeg', ['-v', 'error', '-y', '-i', path.join(fin, `${n}.mp4`), '-frames:v', '1', path.join(fin, `${n}_cover.jpg`)]);
    md += `## ${n}.mp4  ·  cover ${n}_cover.jpg\n\nTitle of ${n}\n\nThe caption body.\n\n#review\n\n`;
  }
  fs.writeFileSync(path.join(fin, 'post.md'), md);
  const cues = path.join(tmp, 'terms.json');
  fs.writeFileSync(cues, JSON.stringify({ cues: [{ start: .1, end: 1.1, text: 'rak is not rak', alt: 'Bonjour' }, { start: 1.2, end: 1.8, text: 'Ending' }] }));
  const masters = Object.fromEntries(CLIPS.map(n => {
    const master = path.join(tmp, n + '.mp4');
    fs.copyFileSync(path.join(fin, n + '.mp4'), master);
    return ['final/' + n + '.mp4', { master, cues }];
  }));
  fs.mkdirSync(path.join(work, '.vstudio'), { recursive: true });
  fs.writeFileSync(path.join(work, '.vstudio', 'masters.json'), JSON.stringify(masters));
  if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
  app = await electron.launch({
    args: [path.resolve(import.meta.dirname, '../..')],
    env: { ...process.env, DESK_USER_DATA: path.join(tmp, 'profile'), VSTUDIO_HOME: path.join(tmp, 'vhome'), DESK_HISTORY_WATCH: watch, DESK_STUDIO: '1', VSTUDIO_DEFAULT_PERSONA: '1', DESK_HIDE_WINDOW: '1', DESK_SHARED_CACHE: path.join(tmp, 'cache'), DESK_HF_HUB: '', DESK_SKIP_FIRST_RUN: '1', VITE_DEV_SERVER_URL: '' },
  });
  page = await app.firstWindow();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForURL(/^app:\/\/desk\//);
  await page.evaluate(() => localStorage.setItem('i18n.strict', '1'));
  await expect.poll(async () => (await api<{ mode: string }>('/api/health')).mode, { timeout: 30000 }).toBe('real');
});

test.afterAll(async () => {
  await closeApp(app);
});

const api = <T,>(p: string) =>
  page.evaluate(async (u) => {
    const info = await window.desk.engineInfo();
    return (await fetch(info.baseUrl + u, { headers: { Authorization: `Bearer ${info.token}` } })).json();
  }, p) as Promise<T>;
const projectId = async () => {
  for (let i = 0; i < 60; i++) {
    const h = await api<{ items: { id: string; dir: string }[] }>('/api/history');
    const e = h.items.find((x) => x.dir === work);
    if (e) return e.id;
    await page.waitForTimeout(500);
  }
  throw new Error('project not found');
};

test('select individual occurrences across clips and undo the group', async () => {
  const id = await projectId();
  const text = async (clip: string) => (await api<{ captions: { text: string }[] }>(`/api/outputs/${id}/${clip}`)).captions[0].text;
  await page.evaluate(h => (location.hash = h), `#/p/${id}/clip/A_hook`);
  await expect(page.getByTestId('caption-terms')).toBeVisible({timeout: 15000});
  await shot(page, 'terms-entry');
  await page.getByTestId('caption-terms').click();
  const dialog = page.locator('dialog.caption-terms');
  await dialog.locator('input.inp').first().fill('ak');
  await dialog.getByText('Find matches').click();
  const choices = dialog.locator('.term-list input');
  await expect(dialog.getByRole('status')).toBeVisible();
  await expect(choices).toHaveCount(0);
  await dialog.getByTestId('term-partial').check();
  await dialog.getByText('Find matches').click();
  await expect(choices).toHaveCount(6);
  await dialog.getByTestId('term-partial').uncheck();
  await expect(choices).toHaveCount(0);
  await dialog.locator('input.inp').first().fill('rak');
  await dialog.locator('input.inp').last().fill('RAG');
  await dialog.getByText('Find matches').click();
  const listen = dialog.getByTestId('term-listen');
  await listen.first().click();
  const audio = dialog.locator('audio');
  await expect.poll(() => audio.evaluate((el: HTMLAudioElement) => !el.paused && el.currentTime > .05)).toBe(true);
  await listen.nth(2).click();
  await expect(audio).toHaveCount(1);
  await expect(listen.nth(2)).toHaveAttribute('aria-pressed', 'true');
  await listen.nth(2).click();
  await expect(audio).toHaveCount(0);
  await expect(choices).toHaveCount(6);
  await expect(dialog.getByTestId('apply-terms')).toBeDisabled();
  await choices.nth(0).check();
  await choices.nth(2).check();
  await shot(page, 'caption-terms');
  await dialog.getByTestId('apply-terms').click();
  await expect(dialog.getByText('Undo these corrections')).toBeVisible();
  expect(await Promise.all(CLIPS.map(text))).toEqual(['RAG is not rak', 'RAG is not rak', 'rak is not rak']);
  await dialog.getByText('Undo these corrections').click();
  await expect(dialog.getByText('Corrections undone')).toBeVisible();
  expect(await Promise.all(CLIPS.map(text))).toEqual(CLIPS.map(() => 'rak is not rak'));
  await expect(page.locator('body')).not.toContainText('⟦');
});

test('save only the current subtitles, with incomplete files clearly marked', async () => {
  const id = await projectId();
  await page.evaluate(h => (location.hash = h), `#/p/${id}/clip/B_story`);
  const delivery = page.getByTestId('flow-delivery');
  await expect(delivery).toBeVisible({ timeout: 15000 });
  if (await delivery.getAttribute('aria-pressed') !== 'true') await delivery.click();
  await page.locator('.flow-out').getByTestId('caption-delivery').click();
  const panel = page.getByTestId('caption-delivery-dialog');
  await expect(panel.getByTestId('caption-gaps')).toContainText('00:00:01.200');
  const check = panel.getByTestId('caption-check');
  await check.locator('summary').click();
  await expect(check).toContainText('Bonjour');
  await expect(check).toContainText('Missing translation');
  const play = panel.getByTestId('caption-audition');
  // Observe the actual buffers handed to Chromium, including contexts detached from the UI.
  const played = await page.evaluateHandle(() => {
    const nodes: AudioBufferSourceNode[] = [];
    const start = AudioBufferSourceNode.prototype.start;
    AudioBufferSourceNode.prototype.start = function (...args) {
      nodes.push(this);
      start.apply(this, args);
    };
    return nodes;
  });
  await play.last().click();
  await expect.poll(() => played.evaluate(nodes => nodes[0]?.buffer?.duration)).toBeCloseTo(.6, 2);
  expect(await played.evaluate(nodes => nodes[0].buffer!.getChannelData(0).some(x => Math.abs(x) > .01))).toBe(true);
  await play.first().click();
  await expect.poll(() => played.evaluate(nodes => nodes[1]?.buffer?.duration)).toBeCloseTo(1, 2);
  await expect.poll(() => played.evaluate(nodes => nodes[0].context.state)).toBe('closed');
  await check.locator('summary').click();
  await expect.poll(() => played.evaluate(nodes => nodes[1].context.state)).toBe('closed');
  await page.keyboard.press('Escape');
  await expect(panel).toHaveCount(0);
  await page.locator('.flow-out').getByTestId('caption-delivery').click();
  await expect(panel).toBeVisible();
  await shot(page, 'delivery-check');
  const folder = fs.mkdtempSync(path.join(tmp, 'subs-'));
  const pick = (dir: string) => app.evaluate(({dialog}, target) => {
    dialog.showOpenDialog = (async () => ({ canceled: !target, filePaths: target ? [target] : [] })) as typeof dialog.showOpenDialog;
  }, dir);
  await pick('');
  await panel.getByTestId('caption-save-all').click();
  await expect(panel.getByTestId('caption-save-all')).toBeEnabled();
  expect(fs.readdirSync(folder)).toHaveLength(0);
  // Neither disabling the save button nor replacing it should send keys to the editor.
  const background = await page.evaluateHandle(() => {
    const keys: string[] = [];
    window.addEventListener('keydown', e => keys.push(e.key));
    return keys;
  });
  const picker = await app.evaluateHandle(({dialog}, dir) => {
    let finish: (() => void) | undefined;
    dialog.showOpenDialog = (async () => {
      await new Promise<void>(resolve => { finish = resolve; });
      return { canceled: false, filePaths: [dir] };
    }) as typeof dialog.showOpenDialog;
    return { ready: () => !!finish, choose: () => finish?.() };
  }, folder);
  await panel.getByTestId('caption-save-all').click();
  await expect.poll(() => picker.evaluate(p => p.ready())).toBe(true);
  await page.keyboard.press('Space');
  await page.keyboard.press('Delete');
  await page.keyboard.press('e');
  await picker.evaluate(p => p.choose());
  await expect(panel).toContainText('PARTIAL_1_missing.srt');
  await pick(folder);
  await shot(page, 'delivery-saved');
  await page.keyboard.press('Space');
  await panel.getByRole('status').click();
  await page.keyboard.press('Delete');
  await page.keyboard.press('e');
  expect(await background.evaluate(keys => keys.slice())).toEqual([]);
  await expect(panel).toBeVisible();
  const first = fs.readdirSync(folder)[0];
  const files = fs.readdirSync(path.join(folder, first));
  expect(files).toHaveLength(5);
  expect(files.filter(n => n.includes('PARTIAL_1_missing'))).toHaveLength(3);
  await panel.getByText('Close', {exact:true}).click();
  await delivery.click();
  await page.getByTestId('editor-export').click();
  await page.getByTestId('caption-delivery').filter({visible:true}).click();
  await check.locator('summary').click();
  await expect(play.first()).toBeVisible();
  expect(await play.first().evaluate(el => {
    const rect = el.getBoundingClientRect();
    return el.contains(document.elementFromPoint(rect.right - 4, rect.top + rect.height / 2));
  })).toBe(true);
  await shot(page, 'delivery-audition');
  await panel.getByTestId('caption-save-source').click();
  await expect(panel).toContainText('2 files');
  const second = fs.readdirSync(folder).find(n => n !== first)!;
  expect(fs.readdirSync(path.join(folder, second)).sort()).toEqual(['B_story.source.srt', 'B_story.source.vtt']);
  expect(fs.readdirSync(path.join(folder, first))).toEqual(files);
  await expect(page.locator('body')).not.toContainText('⟦');
});
