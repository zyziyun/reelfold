// The Studio with the REAL engine sidecar (no mock engine), isolated temp profile, window hidden, the Studio flag on.
// A tiny synthetic talk (fixture/real_project.py: tone-burst words + the engine tests' fake transcriber, the only
// fakes) that the engine parks at a filler question: the Studio lists that clip under Needs you with the question in
// plain words, answering it on its page continues the run (the row moves on by itself), the review before publishing
// is answered in a row (连着看), and the made clip opens as its one page with its words.
import { _electron as electron, expect, test, type ElectronApplication, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { closeApp } from './closeApp';

let app: ElectronApplication;
let page: Page;
let project = '';
let id = '';
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vsdesk-studioreal-'));
const REPO = path.resolve(import.meta.dirname, '../../../..');
const SHOTS = process.env.DESK_SHOTS_DIR ?? path.resolve(import.meta.dirname, '../../test-results/studio');
fs.mkdirSync(SHOTS, { recursive: true });
const engineEnv = {
  VSTUDIO_HOME: path.join(tmp, 'vhome'),
  VSTUDIO_BATCH_BENCH: path.join(tmp, 'bench.json'),
  VSTUDIO_DEFAULT_PERSONA: '1',
  VSTUDIO_TEST_TRUTH: path.join(tmp, 'truth.json'),
  VSTUDIO_LLM_PROVIDER: 'none',
  ...Object.fromEntries(['SEGMENT_PLAN', 'PROOFREAD', 'GLOSSARY', 'COPY', 'SCRIPT', 'PLANNER', 'INTAKE', 'OUTPUT_EDIT'].map((t) => [`VSTUDIO_LLM_${t}_PROVIDER`, 'none'])),
};

test.describe.configure({ mode: 'serial' });

test.beforeAll(async () => {
  test.setTimeout(300000);
  const env: NodeJS.ProcessEnv = { ...process.env, ...engineEnv, PYTHONPATH: path.join(REPO, 'lib') };
  for (const k of ['ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'VSTUDIO_PERSONA']) delete env[k];
  const out = execFileSync(process.env.DESK_PYTHON || 'python3', [path.join(import.meta.dirname, 'fixture/real_project.py'), tmp], { env, encoding: 'utf8' });
  const fx = JSON.parse(out.trim().split('\n').pop()!) as { dir: string; pending: string[][] };
  expect(fx.pending).toEqual([['talk', 'filler']]);
  project = fx.dir;
  app = await electron.launch({
    args: [path.resolve(import.meta.dirname, '../..')],
    env: { ...env, PYTHONPATH: '', DESK_STUDIO: '1', DESK_ENGINE_MOCK: '', DESK_USER_DATA: path.join(tmp, 'profile'), DESK_HISTORY_WATCH: '', DESK_HIDE_WINDOW: '1', DESK_SHARED_CACHE: path.join(tmp, 'cache'), DESK_HF_HUB: '', DESK_SKIP_FIRST_RUN: '1', VITE_DEV_SERVER_URL: '' },
  });
  page = await app.firstWindow();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForURL(/^app:\/\/desk\//);
  await page.evaluate(async () => {
    localStorage.setItem('i18n.strict', '1');
    await window.desk.setSettings({ lang: 'en' });
  });
  await page.reload();
  await page.waitForURL(/^app:\/\/desk\//);
  expect((await page.evaluate(() => window.desk.engineInfo())).mode).toBe('real');
  await expect
    .poll(async () => (await api<{ items: { id: string; dir: string }[] }>('/api/history')).items.find((i) => fs.realpathSync(i.dir) === fs.realpathSync(project))?.id ?? '', { timeout: 60000 })
    .not.toBe('');
  id = (await api<{ items: { id: string; dir: string }[] }>('/api/history')).items.find((i) => fs.realpathSync(i.dir) === fs.realpathSync(project))!.id;
});

test.afterAll(async () => {
  await closeApp(app);
});

const hash = (h: string) => page.evaluate((x) => (location.hash = x), h);
const shot = (name: string) => page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
const api = <T,>(p: string) =>
  page.evaluate(async (u) => {
    const info = await window.desk.engineInfo();
    const r = await fetch(info.baseUrl + u, { headers: { Authorization: `Bearer ${info.token}` } });
    return r.json();
  }, p) as Promise<T>;
const row = () => page.locator(`[data-testid=studio-row][data-row="${id}/talk"]`);

test('a local reference contributes timing only when requested', async () => {
  const sample = path.join(tmp,'study.mp4');
  execFileSync('ffmpeg', ['-loglevel','error','-f','lavfi','-i','color=red:s=160x90:d=1','-f','lavfi','-i','color=blue:s=160x90:d=1',
    '-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0','-c:v','libx264',sample]);
  await hash('#/');
  const input = page.getByTestId('composer-input');
  await input.fill('Keep this');
  await page.getByTestId('composer-reference').click();
  await page.getByTestId('ref-file').setInputFiles(sample);
  await page.locator('dialog.flow-study textarea').fill('private note');
  await page.getByTestId('ref-analyze').click();
  await expect(page.getByTestId('ref-use')).toBeVisible({timeout:15000});
  await expect(input).toHaveValue('Keep this');
  await page.getByTestId('ref-use').click();
  expect(await input.inputValue()).toMatch(/Keep this[\s\S]+1.00/);
  expect(await input.inputValue()).not.toMatch(/study.mp4|private note/);
  await input.fill('');
});

test('the parked clip is under Needs you with its question in words; answering it on its page continues the run', async () => {
  test.setTimeout(300000);
  await hash('#/studio');
  await expect(page.getByTestId('studio')).toBeVisible({ timeout: 30000 });
  await expect(row()).toHaveAttribute('data-group', 'you', { timeout: 60000 });
  await expect(row()).toContainText(/然后|filler|Cut/i);
  await row().click();
  const q = page.getByTestId('inbox-preview');
  await expect(q).toHaveAttribute('data-kind', 'filler-confirm', { timeout: 30000 });
  await expect(page.getByTestId('inbox-option')).toContainText('Cut “然后”');
  await shot('R1-studio-question');
  await page.getByTestId('inbox-confirm').click();
  await expect(page.locator('.toast.error, [data-error="true"]')).toHaveCount(0);
  // the run goes on by itself: the clip is made (its page opens in place) and stops at the review before publishing,
  // pinned on the page - still Needs you, now that question
  await expect(page.getByTestId('editor')).toHaveAttribute('data-layout', 'studio', { timeout: 180000 });
  await expect(page.getByTestId('studio-question')).toBeVisible({ timeout: 60000 });
  await expect(row()).toHaveAttribute('data-group', 'you');
  await shot('R1b-studio-made-review');
});

test('the review in a row confirms on the clip page; the made clip opens with its words', async () => {
  test.setTimeout(240000);
  await page.getByTestId('studio-f-all').click();
  await page.getByTestId('studio-in-row').click();
  await expect(page.getByTestId('triage-count')).toHaveText('1 of 1', { timeout: 30000 });
  await expect(page.getByTestId('studio-question')).toBeVisible();
  await expect(page.getByTestId('pin-publish-help')).toBeVisible({ timeout: 30000 });
  await expect(page.getByTestId('pin-confirm')).toHaveClass(/primary/);
  await page.getByTestId('pin-confirm').click();
  await expect
    .poll(async () => (await api<{ items: { id: string; live?: { state?: string } }[] }>('/api/history')).items.find((i) => i.id === id)?.live?.state, { timeout: 150000, intervals: [2000] })
    .toBe('done');
  await hash('#/studio');
  // Finishing the inline queue returns to Needs you. Show all videos to check the reviewed clip.
  await page.getByTestId('studio-f-all').click();
  await expect(row()).toHaveAttribute('data-group', 'ready', { timeout: 60000 });
  await row().click();
  await expect(page.getByTestId('editor')).toHaveAttribute('data-layout', 'studio', { timeout: 30000 });
  await expect(page.locator('[data-testid=transcript-body] .w').first()).toBeVisible({ timeout: 30000 }); // words on open
  await expect(page.getByTestId('transcript-listen')).toHaveCount(0);
  await shot('R2-studio-clip-real');
});

test('title + copy + cover + schedule on the clip page: 5 clicks including delivery', async () => {
  test.setTimeout(240000);
  await page.evaluate(async () => window.desk.setSettings({ defaultPlatforms: ['youtube', 'tiktok', 'xiaohongshu'] }));
  await hash('#/studio');
  await row().click();
  await expect(page.getByTestId('editor')).toHaveAttribute('data-layout', 'studio', { timeout: 30000 });
  let clicks = 0;
  const click = async (l: ReturnType<typeof page.getByTestId>) => {
    clicks++;
    await l.click();
  };
  await click(page.getByTestId('flow-delivery'));
  // cover: a frame
  await expect(page.getByTestId('ci-cover').first()).toBeVisible({ timeout: 30000 });
  await click(page.getByTestId('ci-cover').nth(2));
  await expect(page.getByTestId('ci-render')).toBeVisible({ timeout: 15000 });
  // Schedule this clip's own target (Xiaohongshu), not every default platform.
  const slot = page.getByTestId('flow-slots').locator('input');
  await expect(slot).toHaveCount(1);
  expect(Date.parse(await slot.inputValue())).toBeGreaterThan(Date.now());
  await click(page.getByTestId('studio-schedule'));
  await expect(page.getByTestId('studio-scheduled')).toBeVisible({ timeout: 15000 });
  // the copy, per platform (the post section under the transcript)
  const cap = page.getByTestId('pb-caption');
  await click(cap);
  await cap.fill('One recording, a week of posts. #creator');
  // the title, in the header
  await click(page.getByTestId('editor-title-edit'));
  await page.getByTestId('editor-title-input').fill('一条录像变一周内容');
  await page.getByTestId('editor-title-input').press('Enter');
  await expect(page.getByTestId('editor-title')).toHaveText('一条录像变一周内容');
  await expect
    .poll(async () => (await api<{ posts: { item: string; clip: string; title: string; caption: string }[] }>('/api/calendar')).posts.filter((p) => p.item === id && p.clip === 'talk').map((p) => p.title), { timeout: 15000 })
    .toEqual(['一条录像变一周内容']);
  await expect(page.getByTestId('ci-render')).toHaveAttribute('data-phase', 'done', { timeout: 180000 });
  await shot('R3-studio-delivery');
  expect(clicks).toBe(5);
  fs.writeFileSync(path.join(SHOTS, 'clicks-studio.json'), JSON.stringify({ title_copy_cover_schedule: clicks, screens: 1, layout: 'A (Studio)' }));
});


test('review a real cover and its centered grid crop before saving', async () => {
  test.setTimeout(120000);
  await page.getByTestId('cover-open').click();
  await page.getByTestId('cover-title').fill('My cover');
  await page.getByTestId('cover-treatment').selectOption('band');
  await page.getByTestId('cover-preview').click();
  const trial = page.getByTestId('cover-trial');
  await trial.waitFor({timeout:90000});
  await trial.evaluate((el:HTMLImageElement)=>el.decode());
  await page.getByTestId('crop-3:4').click();
  const box = (await trial.boundingBox())!;
  expect(box.width/box.height).toBeCloseTo(0.75,2);
  await page.getByTestId('cover-title').fill('New title');
  await expect(trial).toHaveCount(0);
  await page.keyboard.press('Escape');
});
