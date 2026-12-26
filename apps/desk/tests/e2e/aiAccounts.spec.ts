// Runs the app with the Studio off (DESK_STUDIO=0): the pages before the Studio (2026-10 review step 7) stay
// supported behind its flag, and this spec covers them.
// AI accounts & models (window hidden, mock engine, isolated profile, mocked CLI status via DESK_AI_MOCK):
// Settings -> the page shows Claude Code "login expired" and Codex "logged in" -> 登录 opens the in-app terminal,
// the (fake) login command exits -> the status is checked again (logged in · Max) -> switch the default provider ->
// the 让 AI 改 panel's provider chip and the composer chip show it; both languages, no missing keys.
import { _electron as electron, expect, test, type ElectronApplication, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { closeApp } from './closeApp';

let app: ElectronApplication;
let page: Page;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vsdesk-ai-'));
const mock = path.join(tmp, 'ai-mock');
const watch = path.join(tmp, 'demos');
const work = path.join(watch, 'aiwork');

const row = (provider: string, kind: string, state: string, extra: Record<string, unknown> = {}) => ({
  provider,
  kind,
  state,
  ready: ['logged-in', 'configured', 'ready'].includes(state),
  can_login: kind === 'subscription-cli',
  can_logout: kind === 'subscription-cli',
  install: { url: 'https://example.com/install', command: 'install it' },
  ...extra,
});
const status = (claude: string) => ({
  providers: [
    row('claude-code', 'subscription-cli', claude, { verified: true, account: { email: 'me@example.com', plan: 'max', auth_method: 'claude.ai' }, version: '2.1.153 (Claude Code)' }),
    row('codex', 'subscription-cli', 'logged-in', { account: { auth_method: 'chatgpt' } }),
    row('anthropic', 'api', 'not-configured', { key_env: 'ANTHROPIC_API_KEY' }),
    row('deepseek', 'api', 'not-configured', { key_env: 'DEEPSEEK_API_KEY' }),
    row('ollama', 'local', 'server-down', { base_url: 'http://localhost:11434/v1' }),
  ],
});

test.describe.configure({ mode: 'serial' });

test.beforeAll(async () => {
  fs.mkdirSync(mock, { recursive: true });
  fs.writeFileSync(path.join(mock, 'status.json'), JSON.stringify(status('expired')));
  fs.writeFileSync(path.join(mock, 'status-ok.json'), JSON.stringify(status('logged-in')));
  // the models each provider can use (python -m vstudio.llm models --json): Codex's catalog of a ChatGPT login
  fs.writeFileSync(
    path.join(mock, 'models.json'),
    JSON.stringify({
      providers: [
        { provider: 'claude-code', source: 'list', models: [{ id: 'claude-opus-5-5', label: 'Opus 5.5', family: 'opus', version: '5.5', aliases: ['opus'] }, { id: 'claude-sonnet-5-5', label: 'Sonnet 5.5', family: 'sonnet', version: '5.5', aliases: ['sonnet'] }] },
        { provider: 'codex', source: 'cli', cli_default: 'gpt-6-astra', models: [{ id: 'gpt-6-luna', label: 'GPT-6-Luna' }], problem: { code: 'codex-model-unsupported', params: { model: 'gpt-6-astra', suggest: 'gpt-6-luna' }, message: 'Codex is set to use “gpt-6-astra”, which your Codex login can’t use.', message_zh: 'Codex 设置的模型是「gpt-6-astra」，你现在的 Codex 登录用不了。' } },
      ],
    }),
  );
  const persona = { provider: 'claude-code', model: null, fallback: ['codex'] };
  fs.writeFileSync(
    path.join(mock, 'routes.json'),
    JSON.stringify(Object.fromEntries(['default', 'segment_plan', 'proofread', 'glossary', 'copy', 'intake', 'output_edit'].map((k) => [k, persona]))),
  );
  // the "CLI login": prints, waits for a pasted code, then the login is fixed (status-ok.json) and it exits
  const script = `printf 'Opening your browser to sign in\\r\\nPaste code: '; read code; printf "got %s\\r\\n" "$code"; cp '${path.join(mock, 'status-ok.json')}' '${path.join(mock, 'status.json')}'; exit 0`;
  // Windows: the same login as a .cmd (what an npm-installed CLI is there), so the sheet runs it through cmd.exe
  const cmdFile = path.join(mock, 'login.cmd');
  fs.writeFileSync(cmdFile, ['@echo off', 'echo Opening your browser to sign in', 'set /p code=Paste code: ', 'echo got %code%', `copy /y "${path.join(mock, 'status-ok.json')}" "${path.join(mock, 'status.json')}" >nul`, 'exit /b 0', ''].join('\r\n'));
  const command = process.platform === 'win32' ? [cmdFile] : ['/bin/sh', '-c', script];
  fs.writeFileSync(path.join(mock, 'login.json'), JSON.stringify({ 'claude-code:login': { command, display: 'claude auth login', env_unset: ['ANTHROPIC_API_KEY'] } }));
  // one clip for the 让 AI 改 panel
  fs.mkdirSync(path.join(work, 'final'), { recursive: true });
  execFileSync('ffmpeg', ['-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=180x320:rate=30:duration=3', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=3', '-shortest', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', path.join(work, 'final', 'A_test.mp4')]);
  app = await electron.launch({
    args: [path.resolve(import.meta.dirname, '../..')],
    env: {
      ...process.env,
      DESK_ENGINE_MOCK: '1',
      DESK_AI_MOCK: mock,
      DESK_USER_DATA: path.join(tmp, 'profile'),
      VSTUDIO_HOME: path.join(tmp, 'vhome'),
      DESK_HISTORY_WATCH: watch,
      DESK_STUDIO: '0', DESK_HIDE_WINDOW: '1',
      DESK_SHARED_CACHE: path.join(tmp, 'cache'),
      DESK_HF_HUB: '',
      DESK_SKIP_FIRST_RUN: '1',
      VITE_DEV_SERVER_URL: '',
    },
  });
  page = await app.firstWindow();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForURL(/^app:\/\/desk\//);
  await page.evaluate(() => sessionStorage.setItem('v4.pview', 'grid')); // All projects as the grid (the control room: autopilot.spec)
});

test.afterAll(async () => {
  await closeApp(app);
});

const hash = (h: string) => page.evaluate((x) => (location.hash = x), h);
const card = (p: string) => page.getByTestId(`provider-${p}`);

test('settings -> AI: expired Claude login, Codex logged in, keys / local servers in their sheets', async () => {
  await hash('#/settings');
  await page.getByTestId('snav-ai').click();
  await expect(page.getByTestId('ai-accounts')).toBeVisible();
  await expect(page.getByTestId('snav-ai')).toHaveAttribute('data-dot', 'warn', { timeout: 15000 }); // the AI in use needs her
  await expect(card('claude-code').getByTestId('provider-pill')).toHaveAttribute('data-state', 'expired', { timeout: 15000 });
  await expect(card('claude-code').getByTestId('provider-pill')).toHaveText(/Login expired/);
  await expect(card('claude-code').getByTestId('login-claude-code')).toHaveText('Sign in again');
  await expect(card('codex').getByTestId('provider-pill')).toHaveAttribute('data-state', 'logged-in');
  await expect(page.getByTestId('ai-fallback-sentence')).toHaveText(/tries Codex and tells you/);
  // API keys and local models live in their sheets
  await page.getByTestId('ai-add-key').click();
  await expect(card('deepseek').getByTestId('provider-pill')).toHaveText('Not set up');
  await page.keyboard.press('Escape');
  await page.getByTestId('ai-local-setup').click();
  await expect(card('ollama').getByTestId('provider-pill')).toHaveText('Local server not running');
  await page.keyboard.press('Escape');
  // the fallback order: one sentence on the page, the editor in a sheet
  await page.getByTestId('ai-order').click();
  await expect(page.getByTestId('route-default-provider')).toHaveValue('claude-code'); // the persona's routes
  await expect(page.getByTestId('route-default-fallbacks').getByTestId('fallback-item')).toHaveText(/Codex/);
  await page.keyboard.press('Escape');
  // General's status line: the mock engine is demo mode, which outranks the AI (one thing at a time)
  await page.getByTestId('snav-general').click();
  await expect(page.getByTestId('settings-status')).toHaveAttribute('data-tone', 'warn');
  await page.getByTestId('snav-ai').click();
});

test('Sign in runs the CLI login in the sign-in sheet (code pasted in the sheet); on exit the status is checked again', async () => {
  await card('claude-code').getByTestId('login-claude-code').click();
  const term = page.getByTestId('login-terminal');
  await expect(term).toBeVisible();
  await expect(term).toContainText('Your browser opened');
  await expect(page.getByTestId('term-wait')).toBeVisible();
  // the terminal is folded under Show details
  await page.getByTestId('signin-details').click();
  await expect(term).toContainText('claude auth login');
  await expect(page.locator('.xterm-rows')).toContainText('Paste code', { timeout: 15000 });
  await page.getByTestId('signin-code').fill('abc123');
  await page.getByTestId('signin-code').press('Enter');
  await expect(page.getByTestId('term-exit')).toBeVisible({ timeout: 15000 });
  await expect(card('claude-code').getByTestId('provider-pill')).toHaveText('Working', { timeout: 15000 });
  await expect(card('claude-code').getByTestId('provider-account')).toContainText('me@example.com');
  await page.getByTestId('term-close').click();
  await expect(term).toHaveCount(0);
  await expect(page.getByTestId('snav-ai')).toHaveAttribute('data-dot', 'ok');
});

test('switching the default provider is explicit and shows up where AI runs', async () => {
  await page.getByTestId('ai-order').click();
  await page.getByTestId('route-default-provider').selectOption('codex');
  await expect(page.getByTestId('route-default-fallbacks').getByTestId('fallback-item')).toHaveText(/Claude Code/);
  await page.getByTestId('route-default-fallbacks').getByTestId('fallback-item').getByRole('button').click();
  await expect(page.getByTestId('route-default-fallbacks').getByTestId('fallback-item')).toHaveCount(0);
  await page.getByTestId('route-default-add-fallback').selectOption('claude-code');
  await expect(page.getByTestId('route-default-fallbacks').getByTestId('fallback-item')).toHaveText(/Claude Code/);
  const file = JSON.parse(fs.readFileSync(path.join(tmp, 'profile', 'llm-routes.json'), 'utf8'));
  expect(file.default).toEqual({ provider: 'codex', fallback: ['claude-code'] });
  expect(file.tasks.output_edit.provider).toBe('codex');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('provider-codex')).toBeVisible(); // the card at the top is now Codex
  // per-job routes are a second page
  await page.getByTestId('ai-perjob').click();
  await expect(page.getByTestId('ai-routes')).toBeVisible();
  await page.getByTestId('ai-jobs-back').click();
  await expect(page.getByTestId('ai-perjob')).toBeVisible();

  await hash('#/');
  await expect(page.getByTestId('composer')).toBeVisible();
  await expect(page.getByTestId('composer-provider-chip')).toHaveCount(0); // Home: where AI runs lives in Settings now
  await page.getByTestId('nav-projects').click();
  await page.getByTestId('project-card').filter({ hasText: 'aiwork' }).click();
  await expect(page.getByTestId('clip-card')).toHaveCount(1);
  if (!(await page.getByTestId('ai-panel').count())) await page.getByTestId('project-chat-open').click();
  // the project's Ask AI panel names no model: where AI runs is chosen in Settings only
  await expect(page.getByTestId('ai-input')).toBeVisible();
  await expect(page.getByTestId('ai-provider-chip')).toHaveCount(0);
  // the edit job on its own AI (Settings › AI › per job): this task only
  await page.evaluate(async () => {
    const doc = await window.desk.ai.routes();
    await window.desk.ai.setRoutes({ ...doc.routes, tasks: { ...doc.routes.tasks, edit: { provider: 'claude-code', fallback: [] } } });
  });
  await expect.poll(() => JSON.parse(fs.readFileSync(path.join(tmp, 'profile', 'llm-routes.json'), 'utf8')).tasks.output_edit.provider).toBe('claude-code');
  await page.getByTestId('ai-input').fill('再紧凑一点');
  await page.getByTestId('ai-input').press('Enter');
  await expect(page.getByTestId('ai-answered-by').first()).toBeVisible({ timeout: 15000 });
});

test('the model: the per-job page; Home’s composer has no /model (the model is chosen in Settings only)', async () => {
  await hash('#/settings/ai/jobs');
  await expect(page.getByTestId('ai-routes')).toBeVisible();
  // the edit job has its own choice (Claude Code, from the chip): its own model
  await page.getByTestId('route-edit-model').selectOption('claude-sonnet-5-5');
  await expect.poll(() => JSON.parse(fs.readFileSync(path.join(tmp, 'profile', 'llm-routes.json'), 'utf8')).tasks.output_edit.model).toBe('claude-sonnet-5-5');
  await page.getByTestId('route-edit-model').selectOption('');
  await hash('#/');
  await expect(page.getByTestId('composer')).toBeVisible();
  // Home's composer has no slash commands: "/mo" is plain text
  await page.getByTestId('composer-input').fill('/mo');
  await expect(page.getByTestId('composer-slash')).toHaveCount(0);
  await page.getByTestId('composer-input').fill('');
});

for (const lang of ['zh-CN', 'en'] as const) {
  test(`the AI accounts page in ${lang}: no missing keys`, async () => {
    await page.evaluate(async (l) => {
      localStorage.setItem('i18n.strict', '1');
      await window.desk.setSettings({ lang: l });
    }, lang);
    await page.reload();
    await page.waitForURL(/^app:\/\/desk\//);
    await hash('#/settings/ai/codex');
    await expect(card('codex').getByTestId('provider-pill')).toHaveAttribute('data-state', 'logged-in', { timeout: 15000 });
    if (lang === 'zh-CN') await expect(page.getByTestId('ai-accounts')).toContainText('按环节选择 AI');
    const missing = await page.evaluate(() => document.body.innerText.match(/⟦[^⟧]+⟧|\baiacc\.[\w.-]+/g));
    expect(missing).toBeNull();
    await page.evaluate(() => localStorage.removeItem('i18n.strict'));
  });
}

test('choose primary and backup per stage, swap, inherit, reload and unify', async () => {
  await hash('#/settings/ai');
  const pick = (stage: string, field: string) => page.getByTestId(`stage-${stage}-${field}`);
  const file = () => JSON.parse(fs.readFileSync(path.join(tmp, 'profile', 'llm-routes.json'), 'utf8'));
  await expect(page.getByTestId('ai-stages')).toBeVisible();
  await pick('default', 'primary').selectOption('codex');
  await pick('default', 'backup').selectOption('claude-code');
  await pick('speech', 'swap').click();
  await expect.poll(() => file().tasks.script.provider).toBe('claude-code');
  await pick('speech', 'model').selectOption('claude-sonnet-5-5');
  await expect.poll(() => file().tasks.proofread.model).toBe('claude-sonnet-5-5');
  await pick('video', 'primary').selectOption('codex');
  await pick('video', 'backup').selectOption('');
  await pick('publish', 'primary').selectOption('openai');
  await pick('publish', 'backup').selectOption('codex');
  await page.getByTestId('ai-dictation').selectOption('faster');
  await page.getByTestId('ai-vision').selectOption('ollama');
  await expect.poll(() => file().vision).toBe('ollama');
  await page.reload();
  await hash('#/settings/ai');
  await expect(pick('publish', 'primary')).toHaveValue('openai');
  await expect(pick('speech', 'backup')).toHaveValue('codex');
  await expect(pick('speech', 'model')).toHaveValue('claude-sonnet-5-5');
  await expect(page.getByTestId('ai-dictation')).toHaveValue('faster');
  const r = file();
  for (const k of ['script', 'proofread', 'glossary']) expect(r.tasks[k]).toMatchObject({ provider: 'claude-code', fallback: [expect.anything()] });
  for (const k of ['planner', 'segment_plan', 'intake', 'output_edit']) {
    expect(r.tasks[k].provider).toBe('codex');
    expect(r.tasks[k].fallback).toBeUndefined();
  }
  expect(r.tasks.copy.provider).toBe('openai');
  await pick('speech', 'primary').selectOption('inherit');
  await expect.poll(() => file().tasks.script).toEqual(file().default);
  page.once('dialog', d => d.dismiss());
  await page.getByTestId('stage-unify').click();
  expect(file().tasks.copy.provider).toBe('openai');
  page.once('dialog', d => d.accept());
  await page.getByTestId('stage-unify').click();
  await expect(pick('video', 'primary')).toHaveValue('inherit');
  for (const entry of Object.values(file().tasks)) expect(entry).toEqual(file().default);
  expect(file().vision).toBe('ollama');
  await pick('default', 'swap').click();
  await expect(pick('default', 'primary')).toHaveValue('claude-code');
  await expect(pick('default', 'backup')).toHaveValue('codex');
  page.once('dialog', d => d.dismiss());
  await page.getByTestId('ai-vision').selectOption('edit');
  await expect(page.getByTestId('ai-vision')).toHaveValue('ollama');
  page.once('dialog', d => d.accept());
  await page.getByTestId('ai-vision').selectOption('edit');
  await expect.poll(() => file().vision).toBe('edit');
});

test('model refresh follows the current login and preserves a saved, unlisted model', async () => {
  const versions = (id: string) => fs.writeFileSync(path.join(mock, 'models.json'), JSON.stringify({
    providers: [
      { provider: 'codex', source: 'cli', models: [{ id, label: id }] },
      { provider: 'claude-code', source: 'cli', models: [{ id: 'opus', label: 'Opus 5.6' }] },
    ],
  }));
  versions('gpt-6.3-astra');
  await page.getByTestId('ai-refresh').click();
  const select = page.getByTestId('model-select-codex');
  await expect(page.getByTestId('model-select-claude-code')).toContainText('Opus 5.6');
  await select.selectOption('gpt-6.3-astra');
  await expect(select).toHaveValue('gpt-6.3-astra');
  versions('gpt-next');
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(select).toContainText('gpt-next');
  await expect(select).toHaveValue('gpt-6.3-astra');
  await expect(select.locator('option:checked')).not.toHaveText('gpt-6.3-astra');
});

test('Ollama screens locally with an independent vision model and saved allowlist', async () => {
  const file = () => JSON.parse(fs.readFileSync(path.join(tmp, 'profile', 'llm-routes.json'), 'utf8'));
  const original = file().default;
  const local = (ids: string[]) => fs.writeFileSync(path.join(mock, 'models.json'), JSON.stringify({
    providers: [{ provider: 'ollama', source: 'server', models: ids.map(id => ({
      id, label: id, vision: id.startsWith('vision'), size: 2_500_000_000,
    })) }],
  }));
  local(['text:4b', 'vision:8b', 'vision:2b']);
  await page.getByTestId('ai-refresh').click();
  await page.getByTestId('ai-vision').selectOption('ollama');
  const picker = page.getByTestId('ai-vision-model');
  await expect(picker).toContainText('vision:8b');
  await expect(picker).not.toContainText('text:4b');
  await picker.selectOption('vision:8b');
  await expect.poll(() => file().visionModel).toBe('vision:8b');
  await page.getByTestId('ai-local-setup').click();
  const sheet = page.getByTestId('ollama-models');
  await sheet.getByTestId('ollama-text-model').selectOption('text:4b');
  await expect.poll(() => file().models.ollama).toBe('text:4b');
  await expect(sheet.getByRole('switch', { name: 'vision:8b' })).toBeDisabled();
  await sheet.getByRole('switch', { name: 'vision:2b' }).click();
  await expect.poll(() => file().ollamaModels).toEqual(['text:4b', 'vision:8b']);
  await page.keyboard.press('Escape');
  await page.reload();
  await hash('#/settings/ai');
  await expect(picker).toHaveValue('vision:8b');
  await expect(picker).not.toContainText('vision:2b');
  local(['text:4b', 'vision:2b', 'vision:new']);
  await page.getByTestId('ai-refresh').click();
  await expect(picker.locator('option:checked')).toHaveText(/Unavailable.*vision:8b/i);
  await expect(picker).not.toContainText('vision:new');
  expect(file().default).toEqual(original);
});
