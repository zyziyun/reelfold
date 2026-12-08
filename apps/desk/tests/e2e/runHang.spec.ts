// A run that hangs (dogfood 2026-12-08 F3: a vlog sat at "Cut 15%" for 31 min, Stop did nothing, the time left froze,
// and after the process was killed there was no Try again). Window hidden, mock engine, isolated profile, the Studio
// on. A project whose run process is alive but frozen (its status heartbeat stopped 15 min ago) reads Stuck under
// Needs you with Try again and Report, and the desk ends the frozen process; a project she stopped reads Stopped by
// you outside In progress, with Try again.
import { _electron as electron, expect, test, type ElectronApplication, type Page } from '@playwright/test';
import { spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { closeApp } from './closeApp';

let app: ElectronApplication;
let page: Page;
let frozen: ChildProcess;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vsdesk-runhang-'));
const vhome = path.join(tmp, 'vhome');
const SHOTS = process.env.DESK_SHOTS_DIR ?? path.resolve(import.meta.dirname, '../../test-results/run-hang');
fs.mkdirSync(SHOTS, { recursive: true });
const now = () => Date.now() / 1000;

function project(id: string, name: string) {
  const dir = path.join(vhome, 'projects', id, `01-${name}`);
  fs.mkdirSync(path.join(dir, '.vstudio'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'project.yaml'), `name: ${name}\nrecipe: vlog\nitems:\n- id: main\n  inputs: {}\n`);
  fs.writeFileSync(path.join(path.dirname(dir), 'intake.json'), '{}');
  return dir;
}

function alive(pid: number) {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

const rowNamed = (name: string) => page.locator('[data-testid=studio-row]', { hasText: name });

test.describe.configure({ mode: 'serial' });

test.beforeAll(async () => {
  const stuck = project('a1b2c3d4e5f6', 'stuck-vlog');
  const stopped = project('f6e5d4c3b2a1', 'stopped-vlog');
  fs.writeFileSync(path.join(vhome, 'projects.json'), JSON.stringify([{ dir: stuck, name: 'stuck-vlog' }, { dir: stopped, name: 'stopped-vlog' }]));
  // the frozen run: a live process leading its own session (as every desk run does), whose heartbeat stopped
  frozen = spawn(process.execPath, ['-e', 'setTimeout(() => {}, 600000)'], { detached: true, stdio: 'ignore' });
  const pid = frozen.pid!;
  const t = now();
  fs.writeFileSync(path.join(stuck, 'desk-pilot.json'), JSON.stringify({ pid, started: t - 1200, offset: 0, exit: null, finished: null }));
  fs.writeFileSync(path.join(stuck, 'desk-pilot.log'), JSON.stringify({ event: 'stage-start', ts: t - 1100, job: 'main', stage: 'cp_edit' }) + '\n');
  fs.utimesSync(path.join(stuck, 'desk-pilot.log'), t - 1100, t - 1100);
  fs.writeFileSync(path.join(stuck, '.vstudio', 'status.json'), JSON.stringify({ status: 'running', stage: 'main:cp_edit', progress: 0.15, eta: 600, started: t - 1200, heartbeat: t - 900, pid }));
  // the stopped run: she pressed Stop and the process is gone
  fs.writeFileSync(path.join(stopped, 'desk-pilot.json'), JSON.stringify({ pid: 999999, started: t - 600, offset: 0, exit: -9, finished: t - 50, stopped: t - 60, stopped_by: 'you' }));
  fs.writeFileSync(path.join(stopped, 'desk-pilot.log'), JSON.stringify({ event: 'stage-start', ts: t - 500, job: 'main', stage: 'cp_edit' }) + '\n');
  app = await electron.launch({
    args: [path.resolve(import.meta.dirname, '../..')],
    env: { ...process.env, DESK_STUDIO: '1', DESK_ENGINE_MOCK: '1', DESK_USER_DATA: path.join(tmp, 'profile'), VSTUDIO_HOME: vhome, DESK_HISTORY_WATCH: path.join(tmp, 'none'), DESK_HIDE_WINDOW: '1', DESK_SHARED_CACHE: path.join(tmp, 'cache'), DESK_HF_HUB: '', DESK_SKIP_FIRST_RUN: '1', VITE_DEV_SERVER_URL: '' },
  });
  page = await app.firstWindow();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForURL(/^app:\/\/desk\//);
  await page.evaluate(async () => {
    localStorage.setItem('i18n.strict', '1');
    await window.desk.setSettings({ lang: 'en', theme: 'studio-dark', defaultPlatforms: ['youtube'] });
  });
  await page.reload();
  await page.waitForURL(/^app:\/\/desk\//);
  await page.evaluate(() => (location.hash = '#/studio'));
  await expect(page.getByTestId('studio')).toBeVisible({ timeout: 30000 });
});

test.afterAll(async () => {
  await closeApp(app);
  if (frozen?.pid && alive(frozen.pid)) process.kill(-frozen.pid, 'SIGKILL'); // only what this test started
});

test('a frozen run reads Stuck under Needs you, with Try again and Report; the desk ends the frozen process', async () => {
  const row = rowNamed('stuck-vlog');
  await expect(row).toHaveCount(1, { timeout: 30000 });
  await expect(row).toHaveAttribute('data-group', 'you');
  await expect(row).toHaveAttribute('data-tone', 'error');
  await expect(row).toContainText('Stuck');
  await expect(row).not.toContainText(/left/); // never a frozen "about 10 min left"
  // a wedged interpreter never comes back: its process group is ended (its run slot frees up)
  await expect.poll(() => alive(frozen.pid!), { timeout: 30000 }).toBe(false);
  await row.click();
  await expect(page.getByText(/Stuck at “Cut”: no progress for \d+ min/).first()).toBeVisible({ timeout: 15000 });
  await expect(page.getByTestId('fail-retry').first()).toBeVisible();
  await expect(page.getByTestId('fail-report').first()).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, 'stuck.png') });
});

test('a run she stopped leaves In progress and offers Try again', async () => {
  await page.evaluate(() => (location.hash = '#/studio'));
  const row = rowNamed('stopped-vlog');
  await expect(row).toHaveCount(1, { timeout: 30000 });
  await expect(row).not.toHaveAttribute('data-group', 'run');
  await expect(row).toContainText('Stopped by you');
  await row.hover();
  await row.locator('xpath=..').getByTestId('row-more').click();
  await expect(page.getByTestId('context-menu').getByTestId('row-retry')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.screenshot({ path: path.join(SHOTS, 'stopped.png') });
});
