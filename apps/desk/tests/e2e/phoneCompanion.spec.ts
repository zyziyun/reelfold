// Phone companion end to end: the REAL engine sidecar (isolated temp profile, fixture/home_projects.py's small day of
// real work), the relay Worker running locally under `wrangler dev` (apps/relay, the phone web app built into
// out/remote), and a phone-sized browser page. Settings › Phone pairs from the QR link; the phone then lists the
// projects with their state, answers a Needs-you question (gone from the desk's inbox), plays a finished clip's
// preview made by the app's ffmpeg and stops the running project; Remove on the desk
// signs the phone out. Needs network access once for `npx wrangler@4`, so in CI it runs only with COMPANION_E2E=1.
import { _electron as electron, chromium, devices, expect, test, type Browser, type ElectronApplication, type Page } from '@playwright/test';
import { execFileSync, spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { closeApp } from './closeApp';

test.skip(process.env.COMPANION_E2E === '0' || (!!process.env.CI && process.env.COMPANION_E2E !== '1'), 'needs wrangler dev: COMPANION_E2E=1');
test.setTimeout(600_000);

let app: ElectronApplication;
let page: Page;
let browser: Browser;
let phone: Page;
let relay: ChildProcess | undefined;
let fx: { a: string; b: string; c: string; d: string; watch: string };
const ids: Record<'a' | 'b' | 'c' | 'd', string> = { a: '', b: '', c: '', d: '' };
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vsdesk-phone-'));
const profile = path.join(tmp, 'profile');
const DESK = path.resolve(import.meta.dirname, '../..');
const REPO = path.resolve(DESK, '../..');
const PORT = 8000 + Math.floor(Math.random() * 900);
/** COMPANION_RELAY=https://remote.reelfold.com runs the same test against the deployed relay instead of wrangler dev */
const LIVE = process.env.COMPANION_RELAY?.replace(/\/+$/, '');
const RELAY = LIVE || `http://127.0.0.1:${PORT}`;
const SHOTS = process.env.PHONE_SHOTS_DIR ?? path.resolve(DESK, 'test-results/phone');

async function waitFor(url: string, ms: number) {
  const end = Date.now() + ms;
  for (;;) {
    try {
      if ((await fetch(url)).ok) return;
    } catch {
      /* not up yet */
    }
    if (Date.now() > end) throw new Error(`${url} did not come up`);
    await new Promise((r) => setTimeout(r, 500));
  }
}

test.beforeAll(async () => {
  test.setTimeout(600_000);
  fs.mkdirSync(SHOTS, { recursive: true });
  if (!LIVE) {
    execFileSync('npm', ['run', 'build:remote'], { cwd: DESK, stdio: 'ignore', timeout: 180_000 });
    relay = spawn('npx', ['-y', 'wrangler@4', 'dev', '--port', String(PORT), '--ip', '127.0.0.1', '--persist-to', path.join(tmp, 'wrangler')], {
      cwd: path.join(REPO, 'apps/relay'),
      stdio: 'ignore',
      env: { ...process.env, WRANGLER_SEND_METRICS: 'false', CI: '1' },
    });
  }
  await waitFor(`${RELAY}/v1/health`, 180_000);

  const engineEnv = {
    VSTUDIO_HOME: path.join(tmp, 'vhome'),
    VSTUDIO_BATCH_BENCH: path.join(tmp, 'bench.json'),
    VSTUDIO_DEFAULT_PERSONA: '1',
    VSTUDIO_LLM_PROVIDER: 'none',
    ...Object.fromEntries(['SEGMENT_PLAN', 'PROOFREAD', 'GLOSSARY', 'COPY', 'SCRIPT', 'PLANNER', 'INTAKE', 'OUTPUT_EDIT'].map((t) => [`VSTUDIO_LLM_${t}_PROVIDER`, 'none'])),
  };
  const env: NodeJS.ProcessEnv = { ...process.env, ...engineEnv, PYTHONPATH: path.join(REPO, 'lib') };
  for (const k of ['ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'VSTUDIO_PERSONA']) delete env[k];
  const out = execFileSync(process.env.DESK_PYTHON || 'python3', [path.join(import.meta.dirname, 'fixture/home_projects.py'), tmp, profile, '--variants'], { env, encoding: 'utf8', timeout: 300_000 });
  fx = JSON.parse(out.trim().split('\n').pop()!);
  app = await electron.launch({
    args: [DESK],
    env: {
      ...env,
      VSTUDIO_TEST_TRUTH: path.join(tmp, 'a', 'truth.json'),
      PYTHONPATH: '',
      DESK_STUDIO: '1',
      DESK_ENGINE_MOCK: '',
      DESK_USER_DATA: profile,
      DESK_HISTORY_WATCH: fx.watch,
      DESK_HIDE_WINDOW: '1',
      DESK_SHARED_CACHE: path.join(tmp, 'cache'),
      DESK_HF_HUB: '',
      DESK_SKIP_FIRST_RUN: '1',
      VITE_DEV_SERVER_URL: '',
      REELFOLD_RELAY: RELAY,
    },
  });
  page = await app.firstWindow();
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.waitForURL(/^app:\/\/desk\//);
  await page.evaluate(async () => {
    localStorage.setItem('i18n.strict', '1');
    await window.desk.setSettings({ lang: 'en' });
  });
  await page.reload();
  await page.waitForURL(/^app:\/\/desk\//);
  expect((await page.evaluate(() => window.desk.engineInfo())).mode).toBe('real');
  const find = async (dir: string) => (await api<{ items: { id: string; dir: string }[] }>('/api/history')).items.find((i) => fs.realpathSync(i.dir) === fs.realpathSync(dir))?.id ?? '';
  for (const k of ['a', 'b', 'c', 'd'] as const) {
    await expect.poll(() => find(fx[k]), { timeout: 60_000 }).not.toBe('');
    ids[k] = await find(fx[k]);
  }
  browser = await chromium.launch();
  phone = await (await browser.newContext({ ...devices['iPhone 13'] })).newPage();
});

test.afterAll(async () => {
  await browser?.close();
  if (app) await closeApp(app);
  relay?.kill();
});

function api<T>(p: string, body?: unknown): Promise<T> {
  return page.evaluate(
    async ([u, b]) => {
      const info = await window.desk.engineInfo();
      const r = await fetch(info.baseUrl + u, {
        method: b === undefined ? 'GET' : 'POST',
        headers: { Authorization: `Bearer ${info.token}`, 'Content-Type': 'application/json' },
        body: b === undefined ? undefined : JSON.stringify(b),
      });
      return r.json();
    },
    [p, body] as const,
  ) as Promise<T>;
}

test('pair a phone from Settings and watch, answer, play and stop from it', async () => {
  // the desk: Settings › Phone, turn it on, the relay connects, Add a phone shows the QR code
  await page.evaluate(() => (location.hash = '#/settings/phone'));
  await expect(page.getByTestId('settings-phone')).toBeVisible();
  await page.getByTestId('phone-use').check();
  await expect(page.getByTestId('phone-relay-state')).toHaveAttribute('data-state', 'online', { timeout: 30_000 });
  await page.getByTestId('phone-add').click();
  const qr = page.getByTestId('phone-qr');
  await expect(qr).toBeVisible();
  const link = (await qr.getAttribute('data-link'))!;
  expect(link.startsWith(`${RELAY}/#`)).toBe(true);
  await page.screenshot({ path: path.join(SHOTS, 'desk-qr.png') });

  // the phone opens the link: pairs, the secret leaves the address bar, the projects show
  await phone.goto(link);
  await expect(phone.getByTestId('rm-app')).toHaveAttribute('data-phase', 'online', { timeout: 30_000 });
  expect(new URL(phone.url()).hash).toBe('');
  await expect(phone.getByTestId('rm-project-row')).toHaveCount(4, { timeout: 30_000 });
  await expect(page.getByTestId('phone-row')).toHaveCount(1);
  await expect(page.getByTestId('phone-pairing')).toHaveCount(0); // the code worked once
  const row = (id: string) => phone.locator(`[data-testid=rm-project-row][data-id="${id}"]`);
  await expect(row(ids.d).getByTestId('rm-state')).toHaveAttribute('data-bucket', 'running');
  await expect(row(ids.c).getByTestId('rm-state')).toHaveAttribute('data-bucket', 'failed');
  await phone.screenshot({ path: path.join(SHOTS, 'phone-projects.png') });

  // Needs you: the parked filler question, approved from the phone, leaves the desk's inbox
  await phone.getByTestId('rm-tab-inbox').click();
  const before = (await api<{ items: { key: string; project: { id: string } }[] }>('/api/inbox')).items.filter((x) => x.project.id === ids.a);
  expect(before.length).toBeGreaterThan(0);
  const card = phone.locator(`[data-testid=rm-inbox-item][data-key="${before[0].key}"]`);
  await expect(card).toBeVisible();
  await phone.screenshot({ path: path.join(SHOTS, 'phone-inbox.png') });
  await card.getByTestId('rm-approve').click();
  // answered on the phone: gone from the desk's inbox (the engine goes on, maybe to its next question)
  await expect.poll(async () => (await api<{ items: { key: string }[] }>('/api/inbox')).items.some((x) => x.key === before[0].key), { timeout: 120_000 }).toBe(false);
  await expect(card).toHaveCount(0, { timeout: 30_000 });

  // a finished clip: its preview is made on the computer and plays on the phone
  await phone.getByTestId('rm-tab-projects').click();
  await row(ids.b).click();
  await expect(phone.getByTestId('rm-clip').first()).toBeVisible({ timeout: 30_000 });
  await phone.getByTestId('rm-play').first().click();
  const video = phone.getByTestId('rm-video').first();
  await expect(video).toBeVisible({ timeout: 180_000 });
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState), { timeout: 30_000 }).toBeGreaterThanOrEqual(1);
  expect(await video.evaluate((v: HTMLVideoElement) => Math.min(v.videoWidth, v.videoHeight))).toBeLessThanOrEqual(540); // the short side
  if (!LIVE) {
    await video.evaluate((el: HTMLVideoElement) => { el.pause(); el.currentTime = 1; });
    await phone.getByTestId('review-note').first().fill('Check the cut');
    await phone.context().setOffline(true);
    await phone.getByTestId('review-save').first().click();
    await expect(phone.getByText('Waiting to sync').first()).toBeVisible();
    await phone.context().setOffline(false);
    await expect(phone.getByText(/1.0s · Check the cut/).first()).toBeVisible({ timeout: 30000 });
    await expect(phone.getByText(/1.0s · Check the cut/)).toHaveCount(1);
    const version = phone.getByTestId('rm-versions').first();
    await expect(version).toBeVisible();
    const orientation = () => video.evaluate((el: HTMLVideoElement) => Math.sign(el.videoWidth - el.videoHeight));
    const first = await orientation();
    await version.selectOption('1');
    await expect(video).toHaveCount(0);
    await phone.getByTestId('rm-play').first().click();
    await expect.poll(orientation, { timeout: 30000 }).toBe(-first);
  }
  await phone.screenshot({ path: path.join(SHOTS, 'phone-clip.png') });
  await phone.getByTestId('rm-back').click();

  // Stop from the phone: the call goes through the allow-list to the engine and comes back without an error (this
  // fixture's "running" status has no desk-started process, so the engine answers {ok, stopped: null})
  await row(ids.d).click();
  phone.once('dialog', (d) => void d.accept());
  const stop = phone.getByTestId('rm-stop');
  await stop.click();
  await expect(stop).toBeEnabled({ timeout: 30_000 });
  await expect(phone.locator('.rm-sub.err')).toHaveCount(0);
  await phone.getByTestId('rm-back').click();

  // Remove on the desk: the phone is signed out
  page.once('dialog', (d) => void d.accept());
  await page.getByTestId('phone-remove').click();
  await expect(page.getByTestId('phone-row')).toHaveCount(0);
  await expect(phone.getByTestId('rm-gate')).toContainText('removed', { timeout: 30_000 });
});
