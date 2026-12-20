// Runs the app with the Studio off (DESK_STUDIO=0): the pages before the Studio (2026-10 review step 7) stay
// supported behind its flag, and this spec covers them.
// The chat-first clip editor (ux/CHAT_EDIT.md, direction C), window hidden, mock engine (desk implementation: no
// model, no network), isolated profile. In English and 简体中文: a request is applied at once (ux/fewer-steps) ->
// before / after on the player -> Undo restores; with "Ask before applying AI edits" a draft card -> adjust it in the
// effect card -> compare -> apply; a second card -> undo the OLDER card only (the later one stays) -> the
// conversation survives a reload; slash commands open cards without the model; the export card shows
// progress per version; the AI-unavailable card; ⌘K, hold C, Esc; one filled button; no missing message keys.
import { _electron as electron, expect, test, type ElectronApplication, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { closeApp } from './closeApp';

let app: ElectronApplication;
let page: Page;
let item = '';
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vsdesk-chat-'));
const watch = path.join(tmp, 'demos');
const fuye = path.join(watch, 'fuye');
// the test engine keeps a chat edit in its "AI is planning" step while HOLD exists, fails it there while FAIL exists
const HOLD = path.join(tmp, 'ask.hold');
const FAIL = path.join(tmp, 'ask.fail');
const FALLBACK = path.join(tmp, 'ask.fallback');

function ffmpeg(args: string[]) {
  execFileSync('ffmpeg', ['-v', 'error', '-y', ...args]);
}

test.describe.configure({ mode: 'serial' });

test.beforeAll(async () => {
  fs.mkdirSync(path.join(fuye, 'final'), { recursive: true });
  const lavfi = (w: number, h: number) => ['-f', 'lavfi', '-i', `testsrc2=size=${w}x${h}:rate=30:duration=6`, '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6', '-shortest', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac'];
  const w = [['你在', 0.2, 0.6], ['副业', 0.6, 1.1], ['当中', 1.1, 1.5], ['其实', 2.4, 2.9], ['底气', 2.9, 3.5], ['很重要', 3.5, 4.4]];
  for (const c of ['A_换圈子', 'B_底气']) {
    ffmpeg([...lavfi(180, 320), path.join(fuye, 'final', `${c}.mp4`)]);
    fs.writeFileSync(path.join(fuye, 'final', `${c}.mp4.asr.json`), JSON.stringify({ segments: [{ start: 0.2, end: 4.4, words: w.map(([word, start, end]) => ({ word, start, end })) }] }));
  }
  app = await electron.launch({
    args: [path.resolve(import.meta.dirname, '../..')],
    env: { ...process.env, DESK_ENGINE_MOCK: '1', DESK_MOCK_STEP: '0.02', DESK_EXPORT_STEP: '0.4', DESK_USER_DATA: path.join(tmp, 'profile'), VSTUDIO_HOME: path.join(tmp, 'vhome'), DESK_HISTORY_WATCH: watch, DESK_STUDIO: '0', DESK_HIDE_WINDOW: '1', DESK_SHARED_CACHE: path.join(tmp, 'cache'), DESK_HF_HUB: '', DESK_SKIP_FIRST_RUN: '1', VITE_DEV_SERVER_URL: '', DESK_MOCK_ASK_HOLD: HOLD, DESK_MOCK_ASK_FAIL: FAIL, DESK_MOCK_ASK_FALLBACK: FALLBACK },
  });
  page = await app.firstWindow();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForURL(/^app:\/\/desk\//);
  await expect(page.getByTestId('engine-status')).toBeVisible({ timeout: 30000 });
  item = await page.evaluate(async () => {
    const info = await window.desk.engineInfo();
    for (let i = 0; i < 60; i++) {
      const h = await (await fetch(info.baseUrl + '/api/history', { headers: { Authorization: `Bearer ${info.token}` } })).json();
      const it = (h.items as { id: string; name: string }[]).find((x) => x.name === 'fuye');
      if (it) return it.id;
      await new Promise((r) => setTimeout(r, 500));
    }
    return '';
  });
  expect(item).toMatch(/^[0-9a-f]{12}$/);
});

test.afterAll(async () => {
  await closeApp(app);
});

const api = (clip: string) =>
  page.evaluate(
    async ([i, c]) => {
      const info = await window.desk.engineInfo();
      return (await fetch(`${info.baseUrl}/api/outputs/${i}/${encodeURIComponent(c)}`, { headers: { Authorization: `Bearer ${info.token}` } })).json();
    },
    [item, clip],
  );

async function openEditor(lang: 'en' | 'zh-CN', clip: string) {
  await page.evaluate(async (l) => {
    localStorage.setItem('i18n.strict', '1');
    await window.desk.setSettings({ lang: l });
  }, lang);
  await page.reload();
  await page.waitForURL(/^app:\/\/desk\//);
  await page.evaluate((h) => (location.hash = h), `#/p/${item}/clip/${encodeURIComponent(clip)}`);
  await expect(page.getByTestId('chat-panel')).toBeVisible({ timeout: 30000 });
}

async function say(s: string) {
  await page.getByTestId('chat-input').fill(s);
  await page.getByTestId('chat-input').press('Enter');
}

async function noMissingKeys() {
  const text = await page.evaluate(() => document.body.innerText);
  expect(text.match(/⟦[^⟧]+⟧/g) ?? []).toEqual([]);
  expect(text.match(/\bce\.[a-zA-Z][\w.-]+/g) ?? []).toEqual([]);
}

const L = {
  en: { pop: 'Pop “底气” when she says it', speed: '1.1x speed', vague: 'Give it more breathing room', trim: '/trim', caps: '/captions' },
  'zh-CN': { pop: '把「底气」弹出来', speed: '1.1倍速', vague: '让节奏更有呼吸感', trim: '/裁剪', caps: '/字幕' },
} as const;

for (const [lang, clip] of [['en', 'A_换圈子'], ['zh-CN', 'B_底气']] as const) {
  const s = L[lang];

  test(`${lang}: a request applies at once -> before / after -> Undo restores; ask first: draft -> adjust -> apply; undo the older card only`, async () => {
    await openEditor(lang, clip);
    // empty state: suggestions from THIS clip (its pause and its words), Export is the one filled button
    await expect(page.getByTestId('chat-empty')).toBeVisible();
    await expect(page.getByTestId('sug-pauses')).toBeVisible();
    await expect(page.getByTestId('sug-pop')).toBeVisible();
    await expect(page.getByTestId('editor-export')).toHaveClass(/primary/);
    await noMissingKeys();

    // act at once, make it undoable (ux/fewer-steps): no Apply step
    await say(s.pop);
    const card = page.getByTestId('applied-card');
    await expect(card).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId('change-card')).toHaveCount(0);
    await expect(page.getByTestId('editor-export')).toHaveClass(/primary/);
    await expect(page.locator('.btn.primary:visible')).toHaveCount(1);
    await expect(page.getByTestId('chat-cost')).toHaveCount(0); // no cost / model line under a reply
    let d = await api(clip);
    expect(d.effects.map((e: { params: { text: string } }) => e.params.text)).toEqual(['底气']);
    // before / after on the player: the clip as it was against now
    await card.getByTestId('applied-compare').click();
    await expect(page.getByTestId('compare-wipe')).toBeVisible();
    await card.getByTestId('applied-compare').click();
    await expect(page.getByTestId('compare-wipe')).toHaveCount(0);
    // Undo restores
    await card.getByTestId('applied-undo').click();
    await expect(page.getByTestId('undone-line')).toHaveCount(1);
    d = await api(clip);
    expect(d.effects).toEqual([]);
    await noMissingKeys();

    // Settings › Ask before applying AI edits: the change waits as a draft card (adjust, compare, apply)
    if (lang === 'en') await page.getByTestId('review-edits').check();
    else {
      await page.evaluate(() => window.desk.setSettings({ askAiEdits: true }));
      await openEditor(lang, clip);
    }
    await say(s.pop);
    const draft = page.getByTestId('change-card');
    await expect(draft).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId('tl-marker-draft').first()).toBeVisible(); // amber on the timeline
    await expect(page.getByTestId('editor-export')).not.toHaveClass(/primary/); // 应用 is now the one filled button
    await expect(page.getByTestId('change-apply')).toHaveClass(/primary/);
    await expect(page.locator('.btn.primary:visible')).toHaveCount(1);
    await draft.getByTestId('change-adjust').first().click();
    const fx = page.getByTestId('card-effect');
    await expect(fx).toBeVisible();
    await fx.getByTestId('fx-colour-E5484D').click();
    await expect(fx.getByTestId('fx-span')).toContainText('0:02.9');
    await fx.getByTestId('card-apply').click();
    await expect(draft).toBeVisible();
    await draft.getByTestId('change-compare').click();
    await expect(page.getByTestId('compare-wipe')).toBeVisible();
    expect((await api(clip)).effects).toEqual([]); // nothing applied yet
    await draft.getByTestId('change-compare').click();
    await draft.getByTestId('change-apply').click();
    await expect(page.getByTestId('applied-card')).toBeVisible();
    await expect(page.getByTestId('editor-export')).toHaveClass(/primary/);
    d = await api(clip);
    expect(d.effects.map((e: { params: { text: string; color: string } }) => [e.params.text, e.params.color])).toEqual([['底气', '#E5484D']]);
    await page.evaluate(() => window.desk.setSettings({ askAiEdits: false }));
    await openEditor(lang, clip);

    // a second change (applied at once), then undo the FIRST one only: the speed change stays
    await say(s.speed);
    await expect(page.getByTestId('applied-line')).toHaveCount(2, { timeout: 15000 }); // the older line + the new card
    await page.getByTestId('applied-line').first().getByTestId('applied-undo').click();
    await expect(page.getByTestId('reverted-line')).toHaveCount(1);
    await expect(page.getByTestId('applied-line')).toHaveCount(1);
    d = await api(clip);
    expect(d.effects).toEqual([]);
    expect(d.speed).toBe(1.1);
    expect(d.steps.length).toBe(3); // pop, speed, revert(pop) (the first pop was undone)

    // hold C: the original
    await page.getByTestId('editor-title').click();
    await page.keyboard.down('c');
    await expect(page.getByTestId('player-badge')).toBeVisible();
    await page.keyboard.up('c');
    await expect(page.getByTestId('player-badge')).toHaveCount(0);

    // the conversation is stored with the clip: a reload rebuilds it
    await page.reload();
    await page.waitForURL(/^app:\/\/desk\//);
    await expect(page.getByTestId('chat-panel')).toBeVisible({ timeout: 30000 });
    await expect(page.getByTestId('chat-me')).toHaveCount(3);
    await expect(page.getByTestId('reverted-line')).toHaveCount(1);
    await page.getByTestId('reverted-restore').click(); // the reverted card comes back
    await expect(page.getByTestId('applied-line')).toHaveCount(2);
    await noMissingKeys();
  });

  test(`${lang}: slash commands open cards without the model; / and ⌘K; Esc`, async () => {
    await page.getByTestId('editor-title').click();
    await page.keyboard.press('ControlOrMeta+k'); // ⌘K is the app-wide jump palette, in the editor too
    await expect(page.getByTestId('palette')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('palette')).toHaveCount(0);
    await page.getByTestId('editor-title').click();
    await page.keyboard.press('/'); // / talks to the chat: the tools
    await expect(page.getByTestId('chat-input')).toBeFocused();
    await expect(page.getByTestId('slash-menu').locator('button')).toHaveCount(6); // the 5 tools, /help
    await expect(page.getByTestId('slash-menu').locator('button').first()).toHaveAttribute('data-testid', 'slash-trim');
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('slash-menu')).toHaveCount(0);

    const before = (await api(clip)).steps.length;
    await say(s.trim);
    const trim = page.getByTestId('card-trim');
    await expect(trim).toBeVisible();
    await expect(page.getByTestId('chat-thinking')).toHaveCount(0); // no model round-trip
    await expect(trim.getByTestId('trim-pause')).toHaveCount(1);
    await trim.getByTestId('card-apply').click();
    await expect(page.getByTestId('card-trim')).toHaveCount(0);
    const d = await api(clip);
    expect(d.steps.length).toBe(before + 1);
    expect(d.cuts.length).toBe(1);

    await say(s.caps);
    await expect(page.getByTestId('caps-burned')).toBeVisible(); // flattened: add only, explained
    await page.keyboard.press('Escape'); // Esc closes the open card
    await expect(page.getByTestId('discarded-line')).toHaveCount(1);
    await noMissingKeys();
  });

  test(`${lang}: the export card shows progress per version`, async () => {
    await page.getByTestId('editor-export').click();
    const ex = page.getByTestId('card-export');
    await expect(ex).toBeVisible();
    await expect(ex.getByTestId('export-go')).toHaveClass(/primary/);
    // Two platforms for the same native 9:16 canvas: a new canvas asks for a remake.
    // the card ticks the clip's own platforms; make it exactly two 9:16 ones
    const ticked = ex.locator('.pf input:checked');
    while (await ticked.count()) await ticked.first().uncheck();
    await ex.getByTestId('pf-tiktok').locator('input').check();
    await ex.getByTestId('pf-douyin').locator('input').check();
    await ex.getByTestId('export-go').click();
    await expect(ex.getByTestId('export-row')).toHaveCount(2);
    await expect(ex.getByTestId('export-stop')).toBeVisible();
    await expect(ex.locator('[data-testid=export-row][data-done="1"]')).toHaveCount(2, { timeout: 20000 });
    await expect(ex.getByTestId('export-state')).toContainText(/All versions are ready|所有版本都好了/);
    // the clip's own platform renders as the clip itself; another one its file already fits exports that file as it
    // is (dogfood 2026-12-08: no needless remake), else it is added as an export and rendered
    const d = await api(clip);
    const asMade = await ex.getByTestId('export-row-state').filter({ hasText: /no change since|做好后没有改动/ }).count();
    expect(asMade + d.exports.filter((e: { target: string }) => ['tiktok:vertical', 'douyin:vertical'].includes(e.target)).length).toBe(1);
  });

  test(`${lang}: no model -> the fallback card, tools still work`, async () => {
    await say(s.vague);
    const off = page.getByTestId('card-offline');
    await expect(off).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId('model-chip-off')).toBeVisible();
    await expect(off.getByTestId('off-connect')).toHaveClass(/primary/);
    await off.getByTestId('off-phrase').first().click(); // "speed 1.1×" is understood without a model: applied at once
    const done = page.getByTestId('applied-card');
    await expect(done).toBeVisible({ timeout: 15000 });
    await done.getByTestId('applied-undo').click(); // Discard became Undo
    await expect(page.getByTestId('undone-line').last()).toBeVisible();
    await noMissingKeys();
    await page.evaluate(() => localStorage.removeItem('i18n.strict'));
  });
}

test('an answered request whose turn never shows up stops the spinner and says so (no endless 「正在看」)', async () => {
  test.setTimeout(60000);
  await openEditor('en', 'A_换圈子');
  // the engine answers /ask but its turn is not in the clip's conversation (the P0-2 failure mode). The engine is the
  // app's own app://desk/api route (main forwards it), which Playwright's network routing does not see: the page's
  // fetch is wrapped instead (EngineClient calls the global fetch on every request)
  await page.evaluate(() => {
    const w = window as unknown as { fetch: typeof fetch; __realFetch?: typeof fetch };
    const real = (w.__realFetch = w.fetch);
    w.fetch = async (input, init) => {
      const r = await real(input, init);
      if (!new URL(String(input)).pathname.endsWith('/ask')) return r;
      const j = await r.json();
      return new Response(JSON.stringify({ ...j, turn: 't99-dead' }), { status: r.status, headers: { 'content-type': 'application/json' } });
    };
  });
  await say('1.1x speed');
  await expect(page.getByTestId('chat-thinking')).toBeVisible();
  await expect(page.getByTestId('chat-lost')).toBeVisible({ timeout: 20000 });
  await expect(page.getByTestId('chat-thinking')).toHaveCount(0);
  await expect(page.getByTestId('chat-lost-retry')).toBeVisible();
  await page.evaluate(() => {
    const w = window as unknown as { fetch: typeof fetch; __realFetch?: typeof fetch };
    if (w.__realFetch) w.fetch = w.__realFetch;
  });
  await page.evaluate(() => localStorage.removeItem('i18n.strict'));
});

test('a request shows its real progress: the step, step x of 4, the AI’s own log; a failure names the step + Retry', async () => {
  test.setTimeout(90000);
  for (const lang of ['en', 'zh-CN'] as const) {
    await openEditor(lang, 'A_换圈子');
    const before = (await api('A_换圈子')).chat?.length ?? 0;
    fs.writeFileSync(HOLD, '');
    await say(lang === 'en' ? '1.1x speed' : '1.1倍速');
    const pg = page.getByTestId('edit-progress');
    await expect(pg).toBeVisible();
    // the engine's "think" step + the simulated Claude Code stream (thinking, the tool call, its result, the reply)
    await expect(pg).toHaveAttribute('data-phase', 'think', { timeout: 15000 });
    await expect(page.getByTestId('edit-phase')).toHaveText(lang === 'en' ? 'The AI is planning the changes' : 'AI 在构思怎么改');
    await expect(page.getByTestId('edit-meta')).toContainText(lang === 'en' ? 'Step 2 of 4' : '第 2/4 步');
    await expect(page.getByTestId('edit-log-line').first()).toBeVisible({ timeout: 15000 });
    expect(await page.getByTestId('edit-log-line').count()).toBeLessThanOrEqual(3); // a rolling tail by default
    await page.getByTestId('edit-log-toggle').click();
    await expect(page.getByTestId('edit-log-line').filter({ hasText: 'Looking at where the pauses are.' })).toBeVisible();
    await expect(page.locator('[data-testid=edit-log-line][data-kind=tool]')).toBeVisible();
    const shown = await page.getByTestId('edit-log').innerText();
    expect(shown.replace(/\\/g, '/')).toContain('clip/transcript.json');
    expect(shown).not.toContain(os.homedir()); // the home folder never shows (redacted to ~ by the engine)
    await expect(page.getByTestId('chat-stop')).toBeVisible();
    await noMissingKeys();
    fs.rmSync(HOLD);
    // answered and applied: the bubble gives way to the reply card
    await expect(page.getByTestId('chat-thinking')).toHaveCount(0, { timeout: 20000 });
    await expect.poll(async () => (await api('A_换圈子')).chat?.length ?? 0, { timeout: 15000 }).toBeGreaterThan(before);
  }
  // a failure in the planning step: named in plain words, Retry works, nothing hangs
  fs.writeFileSync(FAIL, '');
  await say('1.1x speed');
  await expect(page.getByTestId('chat-failed')).toBeVisible({ timeout: 20000 });
  await expect(page.getByTestId('edit-progress')).toHaveAttribute('data-phase', 'failed');
  await expect(page.getByTestId('edit-phase')).toHaveText('停在了：AI 在构思怎么改');
  await expect(page.getByTestId('chat-stop')).toHaveCount(0);
  fs.rmSync(FAIL);
  await page.getByTestId('chat-failed-retry').click();
  await expect(page.getByTestId('chat-failed')).toHaveCount(0);
  await expect(page.getByTestId('chat-thinking')).toHaveCount(0, { timeout: 20000 });
  // the AI she picked fails and another answers: said in the log while it runs and under the reply, never silent
  fs.writeFileSync(FALLBACK, '');
  fs.writeFileSync(HOLD, '');
  await say('1.1倍速');
  await expect(page.getByTestId('edit-progress').getByTestId('fallback-note')).toContainText('Codex', { timeout: 15000 });
  fs.rmSync(HOLD);
  await expect(page.getByTestId('chat-thinking')).toHaveCount(0, { timeout: 20000 });
  await expect(page.getByTestId('chat-ai').last().getByTestId('fallback-note')).toContainText(/Claude Code.*Codex/);
  fs.rmSync(FALLBACK);
  await page.evaluate(() => localStorage.removeItem('i18n.strict'));
});
