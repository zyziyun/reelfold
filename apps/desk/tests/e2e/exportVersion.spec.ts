// Exporting a version the clip already has, with the REAL engine (dogfood 2026-12-08, F5 / F11): exporting the 9:16
// version of a clip made for YouTube + TikTok opened the card with Douyin ticked, asked to "Make a 9:16 version",
// its second answer removed the 9:16 exports and exported nothing, and Show in Finder revealed the pre-edit file;
// a double click opened two cards; there was no save location. On a finished vlog (fixture/vlog_lang_pair.py):
//   * Export… from the 9:16 version: one card (a double click too), the version's own platforms ticked, no resize
//   * never edited: the 9:16 file itself is the export, copied into the folder she picked (remembered)
//   * the vlog's page (no speech): its timeline marks each shot, Captions offers a title / a stamp instead, and with
//     the conversation open the middle column stays readable (F15, F12)
//   * edited: the export renders the edit at 9:16 (renders/), the clip keeps its 9:16 version, and the copy and
//     Show in Finder are the new render
import { _electron as electron, expect, test, type ElectronApplication, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { closeApp } from './closeApp';

let app: ElectronApplication;
let page: Page;
let item = '';
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vsdesk-exportversion-'));
const OUT = path.join(tmp, 'my exports');
fs.mkdirSync(OUT);
const REPO = path.resolve(import.meta.dirname, '../../../..');
const SHOTS = process.env.DESK_SHOTS_DIR ?? path.resolve(import.meta.dirname, '../../test-results/export-version');
fs.mkdirSync(SHOTS, { recursive: true });
const engineEnv = {
  VSTUDIO_HOME: path.join(tmp, 'vhome'),
  VSTUDIO_CACHE: path.join(tmp, 'vcache'),
  VSTUDIO_MUSIC_DIRS: '',
  VSTUDIO_BATCH_BENCH: path.join(tmp, 'bench.json'),
  VSTUDIO_DEFAULT_PERSONA: '1',
  VSTUDIO_LLM_PROVIDER: 'none',
  ...Object.fromEntries(['SEGMENT_PLAN', 'PROOFREAD', 'GLOSSARY', 'COPY', 'SCRIPT', 'PLANNER', 'INTAKE', 'OUTPUT_EDIT', 'EDIT', 'JUDGE'].map((t) => [`VSTUDIO_LLM_${t}_PROVIDER`, 'none'])),
};

type Hist = { items: { id: string; dir: string }[] };
type Doc = { files: { path: string; aspect: string }[]; exports: { target: string }[]; renders: { target: string; file: string; fresh?: boolean }[] };

test.describe.configure({ mode: 'serial' });

test.beforeAll(async () => {
  test.setTimeout(900000); // two real vlogs are made first: minutes on a busy machine
  const env: NodeJS.ProcessEnv = { ...process.env, ...engineEnv, PYTHONPATH: path.join(REPO, 'lib') };
  for (const k of ['ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'VSTUDIO_PERSONA']) delete env[k];
  const out = execFileSync(process.env.DESK_PYTHON || 'python3', [path.join(import.meta.dirname, 'fixture/vlog_lang_pair.py'), tmp, path.join(tmp, 'profile', 'engine-data')], { env, encoding: 'utf8' });
  const fx = JSON.parse(out.trim().split('\n').pop()!) as { en: { dir: string; status: string; item: string } };
  expect(fx.en.status).toBe('done');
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
  const idOf = async () => (await api<Hist>('/api/history')).items.find((i) => fs.realpathSync(i.dir) === fs.realpathSync(fx.en.dir))?.id ?? '';
  await expect.poll(idOf, { timeout: 60000 }).not.toBe('');
  item = await idOf();
  // her folder picker answers with OUT
  await app.evaluate(({ dialog }, dir) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [dir] })) as unknown as typeof dialog.showOpenDialog;
  }, OUT);
});

test.afterAll(async () => {
  await closeApp(app);
});

const shot = (name: string) => page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
const api = <T,>(p: string, body?: unknown) =>
  page.evaluate(
    async ([u, b]) => {
      const info = await window.desk.engineInfo();
      const r = await fetch(info.baseUrl + u, { method: b === undefined ? 'GET' : 'POST', headers: { Authorization: `Bearer ${info.token}`, 'Content-Type': 'application/json' }, body: b === undefined ? undefined : JSON.stringify(b) });
      return r.json();
    },
    [p, body] as const,
  ) as Promise<T>;
const mp4s = () => fs.readdirSync(OUT).filter((f) => f.endsWith('.mp4')).sort();

/** Export… from the 9:16 version: the newest export card, with only TikTok ticked */
const openFrom916 = async () => {
  if (await page.getByTestId('studio-ai-pane').getAttribute('aria-hidden') === 'false') await page.getByTestId('studio-ai-close').click();
  if (!(await page.getByTestId('ci-version-9:16').isVisible())) await page.getByTestId('flow-delivery').click();
  await page.getByTestId('ci-version-9:16').click();
  await expect(page.getByTestId('ci-version-detail')).toHaveAttribute('data-aspect', '9:16');
  // the card not exported yet: a new one, or the one still open from before a reload (never a second one)
  const fresh = page.locator('[data-testid=card-export]:not(:has([data-testid=export-row]))');
  await page.getByTestId('ci-version-export').dblclick();
  await expect(fresh).toHaveCount(1);
  await page.waitForTimeout(1500);
  await expect(fresh).toHaveCount(1); // a double click is one card
  // pin it by its place (it gets its rows once it exports)
  const all = page.getByTestId('card-export');
  const n = await all.count();
  let at = n - 1;
  for (let i = 0; i < n; i++) if ((await all.nth(i).getByTestId('export-row').count()) === 0) at = i;
  const card = all.nth(at);
  // the version's own platforms, never Douyin by default
  await expect(card.getByTestId('pf-tiktok').locator('input')).toBeChecked();
  await expect(card.getByTestId('pf-douyin').locator('input')).not.toBeChecked();
  for (const id of ['youtube-shorts', 'instagram', 'xiaohongshu', 'youtube']) {
    const box = card.getByTestId(`pf-${id}`).locator('input');
    if (await box.isChecked()) await box.uncheck();
  }
  return card;
};

test('a vlog with no speech: shots on the timeline, text instead of captions, a readable page with the chat open', async () => {
  test.setTimeout(120000);
  await page.evaluate((h) => (location.hash = h), `#/p/${item}/clip/main`);
  await expect(page.getByTestId('editor')).toHaveAttribute('data-layout', 'studio', { timeout: 30000 });
  await page.getByTestId('flow-style').locator('summary').click();
  await expect(page.getByTestId('ci-caps-nospeech')).toBeVisible();
  await expect(page.getByTestId('ci-caps-burned')).toHaveCount(0);
  await page.getByTestId('tab-timeline').click();
  await expect(page.getByTestId('tl-film')).toHaveAttribute('data-ready', '1', { timeout: 60000 });
  await expect.poll(() => page.getByTestId('tl-shot-edge').count(), { timeout: 30000 }).toBeGreaterThanOrEqual(2);
  await shot('E0-vlog-timeline-nospeech');
  // the conversation open: the player gives up width, the middle column keeps room
  await page.getByTestId('flow-delivery').click();
  await page.getByTestId('ci-version-export').click();
  await expect(page.getByTestId('studio-ai-pane')).toHaveAttribute('aria-hidden', 'false');
  await expect(page.getByTestId('card-export')).toBeVisible();
  const mid = await page.locator('.cs-ai-pane').boundingBox();
  expect(mid!.width).toBeGreaterThanOrEqual(380);
  await shot('E0b-chat-open-layout');
  await page.getByTestId('card-export').last().getByTestId('card-cancel').click();
  await expect(page.locator('[data-testid=card-export]:not(:has([data-testid=export-row]))')).toHaveCount(0, { timeout: 15000 });
  await page.getByTestId('studio-ai-close').click();
  await page.getByTestId('flow-delivery').click();
  await page.getByTestId('tab-transcript').click();
});

test('an unedited 9:16 version exports as it is, into the folder she picked', async () => {
  test.setTimeout(120000);
  await page.evaluate((h) => (location.hash = h), `#/p/${item}/clip/main`);
  await expect(page.getByTestId('editor')).toHaveAttribute('data-layout', 'studio', { timeout: 30000 });
  const card = await openFrom916();
  await card.getByTestId('export-dir-change').click();
  await expect(card.getByTestId('export-dir')).toHaveAttribute('data-dir', OUT);
  await shot('E1-card-from-916');
  await card.getByTestId('export-go').click();
  await expect(page.getByTestId('resize-choice')).toHaveCount(0);
  const row = card.getByTestId('export-row');
  await expect(row).toHaveCount(1);
  await expect(row).toHaveAttribute('data-done', '1', { timeout: 30000 });
  await expect(row.getByTestId('export-row-state')).toHaveText('Ready: no change since it was made');
  const doc = await api<Doc>(`/api/outputs/${item}/main`);
  const v916 = doc.files.find((f) => f.aspect === '9:16')!;
  await expect.poll(mp4s, { timeout: 15000 }).toHaveLength(1);
  // Show in Finder reveals the copy in her folder: the 9:16 file itself
  const shown = row.getByTestId('export-show');
  await expect(shown).toHaveAttribute('data-file', path.join(OUT, mp4s()[0]));
  expect(fs.statSync(path.join(OUT, mp4s()[0])).size).toBe(fs.statSync(v916.path).size);
  await shot('E2-exported-as-made');
});

test('an edited clip exports a new 9:16 render; its 9:16 version stays; the folder is remembered', async () => {
  test.setTimeout(420000);
  const r = await api<{ ok: boolean }>(`/api/outputs/${item}/main/edit`, { ops: [{ op: 'speed', value: 1.1 }], by: 'you' });
  expect(r.ok).toBe(true);
  await page.reload();
  await expect(page.getByTestId('editor')).toHaveAttribute('data-layout', 'studio', { timeout: 30000 });
  const card = await openFrom916();
  await expect(card.getByTestId('export-dir')).toHaveAttribute('data-dir', OUT);
  await card.getByTestId('export-go').click();
  await expect(page.getByTestId('resize-choice')).toHaveCount(0);
  const row = card.getByTestId('export-row');
  await expect(row).toHaveAttribute('data-done', '1', { timeout: 360000 });
  const doc = await api<Doc>(`/api/outputs/${item}/main`);
  expect(doc.files.some((f) => f.aspect === '9:16')).toBe(true);
  expect(doc.exports.map((x) => x.target)).toContain('tiktok:vertical');
  const render = doc.renders.find((x) => /tiktok/.test(x.target) && x.fresh);
  expect(render?.file).toMatch(/renders[\\/][^\\/]*\.mp4$/);
  await expect.poll(mp4s, { timeout: 15000 }).toHaveLength(2);
  const copy = path.join(OUT, mp4s().find((f) => f.includes('(2)'))!);
  await expect(row.getByTestId('export-show')).toHaveAttribute('data-file', copy);
  expect(fs.statSync(copy).size).toBe(fs.statSync(render!.file).size);
  await shot('E3-exported-edit');
});
