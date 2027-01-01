import { _electron as electron, expect, test } from '@playwright/test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { closeApp } from './closeApp';

function removeReviewFixture(root: string) {
  // A helper process may finish writing the test profile just after Electron exits.
  fs.rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
}

async function reviewApp(clips: number, fakeSpeech = false, seconds = 4) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'reelfold-review-'));
  const files = Array.from({ length: clips }, (_, i) => path.join(root, 'Vlog-' + (i + 1) + '.mp4'));
  execFileSync('ffmpeg', [
    '-v',
    'error',
    '-f',
    'lavfi',
    '-i',
    `testsrc2=s=480x270:r=30:d=${seconds}`,
    '-f',
    'lavfi',
    '-i',
    `sine=frequency=600:duration=${seconds}`,
    '-c:v',
    'libx264',
    '-c:a',
    'aac',
    files[0],
  ]);
  files.slice(1).forEach((f) => fs.copyFileSync(files[0], f));
  return { root, files, app: await launchReview(root, fakeSpeech) };
}

async function launchReview(root: string, fakeSpeech = false) {
  return electron.launch({
    args: [path.resolve(import.meta.dirname, '../..')],
    env: {
      ...process.env,
      DESK_USER_DATA: path.join(root, 'profile'),
      VSTUDIO_HOME: path.join(root, 'home'),
      VSTUDIO_OUTPUT_TRANSCRIBER: path.resolve(import.meta.dirname, 'fixture/import_asr.py') + ':words',
      VSTUDIO_DEFAULT_PERSONA: '1',
      VSTUDIO_CACHE: path.join(root, 'cache'),
      DESK_HISTORY_WATCH: '',
      DESK_ENGINE_MOCK: fakeSpeech ? '1' : '',
      DESK_CREATE: '1',
      DESK_E2E_FAKE_MEDIA: '1',
      DESK_HIDE_WINDOW: '1',
      DESK_SKIP_FIRST_RUN: '1',
      VITE_DEV_SERVER_URL: '',
      VSTUDIO_LLM_PROVIDER: 'none',
      VSTUDIO_LLM_OUTPUT_EDIT_PROVIDER: 'none',
    },
  });
}

async function openReview(app: Awaited<ReturnType<typeof reviewApp>>['app'], files: string[]) {
  const page = await app.firstWindow();
  await page.waitForURL(/^app:\/\/desk\//);
  await page.evaluate(async () => {
    await window.desk.setSettings({ lang: 'en' });
  });
  await page.evaluate(
    (files) => sessionStorage.setItem('v4.composer', JSON.stringify({ prompt: 'Keep me', files: files.slice(0, 2) })),
    files,
  );
  await page.reload();
  await app.evaluate(({ dialog }, paths) => {
    dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: paths })) as typeof dialog.showOpenDialog;
  }, files);
  const get = (id: string) => page.getByTestId('sr-' + id);
  await page.getByTestId('source-review').click();
  await expect(get('choose')).toBeVisible({ timeout: 15000 });
  await expect(get('screen-switch')).toHaveCount(0);
  await get('choose').click();
  const movie = get('video');
  const seek = async (s: number) => {
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.readyState)).toBeGreaterThan(0);
    await movie.evaluate((v: HTMLVideoElement, t) => {
      v.pause();
      v.currentTime = t;
    }, s);
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(s, 1);
  };
  return { page, get, movie, seek };
}

test('review ten clips, keep notes through reload, compare edits and save the chosen clips separately', async () => {
  test.setTimeout(150000);
  const { root, files, app } = await reviewApp(10);
  try {
    const { page, get, movie, seek } = await openReview(app, files);
    await expect(get('row-9')).toBeVisible();
    // A real frame remains visible without a paused decoder for every tile.
    const poster = page.locator('.sr-rail .sr-thumb').first();
    await expect(poster.locator('canvas')).toBeVisible({ timeout: 15000 });
    await expect.poll(() => page.locator('.sr-thumb video').count(), { timeout: 15000 }).toBeLessThanOrEqual(3);
    await poster.hover();
    await expect.poll(() => poster.locator('video').evaluate((v: HTMLVideoElement) => v.readyState)).toBeGreaterThan(1);
    await page.mouse.move(1, 1);
    await expect(poster.locator('video')).toHaveCount(0);
    await expect(poster.locator('canvas')).toBeVisible();
    await seek(1);
    await movie.evaluate((v: HTMLVideoElement) => v.play());
    await page.locator('.source-review textarea').fill('Trim the opening to here');
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
    const pos = await movie.evaluate((v: HTMLVideoElement) => v.currentTime);
    await get('menu').click();
    await expect(page.locator('nav.side')).toBeHidden();
    await get('queue-toggle').click();
    await expect(get('row-0')).toBeHidden();
    await expect(page.locator('.source-review textarea')).toHaveValue('Trim the opening to here');
    expect(await movie.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(pos, 2);
    await get('save').click();
    await expect(page.locator('.sr-notes')).toContainText('Trim the opening');
    await page.reload();
    await expect(page.locator('.sr-notes')).toContainText('Trim the opening');
    await expect(page.locator('nav.side')).toBeHidden();
    await get('menu').click();
    await expect(page.locator('nav.side')).toBeVisible();
    await expect(get('row-0')).toBeHidden();
    await get('queue-toggle').click();
    await expect(get('row-0')).toBeVisible();
    for (const choice of ['both', 'accept', 'original']) {
      await get(choice).click();
      await expect(get(choice)).toHaveAttribute('aria-pressed', 'true');
    }
    await expect(page.locator('.sr-notes')).toContainText('Trim the opening');
    await page.getByRole('button', { name: 'Remove edit', exact: true }).click();
    for (let i = 0; i < 10; i++) {
      await expect(get('row-' + i)).toHaveAttribute('aria-current', 'true');
      await seek(1);
      await get('cut').click();
      await expect(page.locator('.sr-jump')).toHaveCount(1);
      await get('submit').click();
    }
    await expect(get('again')).toBeVisible({ timeout: 60000 });
    await expect(page.locator('.sr-clip.done')).toHaveCount(10);
    await expect(page.locator('.sr-main > .sr-line').first()).not.toContainText(/(?:Pass|Version) \d+/);
    await get('compare').selectOption('0');
    await expect(page.locator('.sr-screen')).toContainText('Version 1');
    await seek(1);
    await expect
      .poll(() =>
        page
          .locator('.sr-screen video')
          .first()
          .evaluate((v: HTMLVideoElement) => v.currentTime),
      )
      .toBeCloseTo(2, 1);
    await get('again').click();
    await expect(get('cut')).toBeVisible();
    await seek(1);
    await get('cut').click();
    await expect(page.locator('.sr-jump')).toHaveCount(1);
    await get('submit').click();
    for (let i = 1; i < 10; i++) {
      await expect(get('row-' + i)).toHaveAttribute('aria-current', 'true');
      await get('submit').click();
    }
    await expect(get('save-all')).toBeVisible({ timeout: 30000 });
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(2, 1);
    await get('row-6').click();
    await get('revise').click();
    await expect(page.locator('.sr-clip.done')).toHaveCount(9);
    await seek(0.5);
    await page.keyboard.press('i');
    await seek(1.5);
    await page.keyboard.press('o');
    await get('op-speed').click();
    await get('save').click();
    await expect(page.locator('.sr-jump')).toContainText('1.5×');
    await get('submit').click();
    await expect(get('save-all')).toBeVisible({ timeout: 30000 });
    await get('row-6').click();
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(2.67, 1);
    await get('revise').click();
    // Entering a new pass mounts the editing player after the engine confirms the revision.
    await expect(get('cut')).toBeVisible();
    await seek(1);
    await app.evaluate(({ dialog }, f) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [f] })) as typeof dialog.showOpenDialog;
    }, files[4]);
    await page.locator('.source-review textarea').fill('Insert a new clip here');
    await expect(page.getByRole('button', { name: /Choose insert/ })).toBeVisible();
    await page.locator('.source-review textarea').fill('穿插一小段视频');
    await page.getByRole('button', { name: /Choose insert/ }).click();
    await get('save').click();
    await expect(page.locator('.sr-jump')).toContainText('Vlog-5.mp4');
    await get('submit').click();
    await expect(get('save-all')).toBeVisible({ timeout: 30000 });
    await get('row-6').click();
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(6.67, 1);
    await get('compare').selectOption('0');
    await seek(2);
    await expect(page.locator('.sr-screen')).toContainText('no matching frame');
    const out = path.join(root, 'clips');
    fs.mkdirSync(out);
    await app.evaluate(({ dialog }, dir) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [dir] })) as typeof dialog.showOpenDialog;
    }, out);
    await get('save-all').click();
    await expect.poll(() => fs.readdirSync(out).length).toBe(10);
    await expect(get('saved')).toContainText('10 files');
    expect(fs.readdirSync(out).every((f) => /^Vlog-\d+ - v\d+\.mp4$/.test(f))).toBe(true);
    await get('save-one').click();
    await expect.poll(() => fs.readdirSync(out).length).toBe(11);
    expect(fs.readdirSync(out).some((f) => f.startsWith('Vlog-7 - ') && f.endsWith('(2).mp4'))).toBe(true);
    const draft = await page.evaluate(() => JSON.parse(sessionStorage.getItem('v4.composer') || '{}'));
    expect(draft.prompt).toBe('Keep me');
    expect(draft.files).toEqual(files.slice(0, 2));
    for (const f of files) expect(fs.existsSync(f)).toBe(true);
  } finally {
    await closeApp(app);
  }
});

test('mix photos and clips, attach assets to a note, rotate, exclude and archive two batches', async () => {
  test.setTimeout(100000);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'mixed-review-'));
  const clip = path.join(root, 'landscape.mp4'),
    pic = path.join(root, 'still.png'),
    extra = path.join(root, 'extra.png');
  execFileSync('ffmpeg', ['-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=3', '-c:v', 'libx264', clip]);
  execFileSync('ffmpeg', ['-v', 'error', '-i', clip, '-frames:v', '1', pic]);
  fs.copyFileSync(pic, extra);
  const app = await electron.launch({
    args: [path.resolve(import.meta.dirname, '../..')],
    env: {
      ...process.env,
      DESK_USER_DATA: path.join(root, 'profile'),
      VSTUDIO_HOME: path.join(root, 'home'),
      VSTUDIO_OUTPUT_TRANSCRIBER: path.resolve(import.meta.dirname, 'fixture/import_asr.py') + ':words',
      VSTUDIO_DEFAULT_PERSONA: '1',
      VSTUDIO_CACHE: path.join(root, 'cache'),
      DESK_HISTORY_WATCH: '',
      DESK_ENGINE_MOCK: '',
      DESK_CREATE: '1',
      DESK_HIDE_WINDOW: '1',
      DESK_SKIP_FIRST_RUN: '1',
      VITE_DEV_SERVER_URL: '',
      VSTUDIO_LLM_PROVIDER: 'none',
      VSTUDIO_LLM_OUTPUT_EDIT_PROVIDER: 'none',
    },
  });
  try {
    const page = await app.firstWindow();
    await page.waitForURL(new RegExp('^app://desk/'));
    const get = (id: string) => page.getByTestId('sr-' + id);
    const choose = async (paths: string[]) =>
      app.evaluate(({ dialog }, paths) => {
        dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: paths })) as typeof dialog.showOpenDialog;
      }, paths);
    await page.evaluate(async () => {
      await window.desk.setSettings({ lang: 'en' });
    });
    await page.reload();
    await expect(page.locator('nav.side').getByTestId('sr-menu')).toBeVisible();
    await get('menu').click();
    await page.getByTestId('source-review').click();
    await expect(page.locator('nav.side')).toBeHidden();
    await get('menu').click();
    await choose([clip, pic, extra]);
    await get('choose').click();
    await expect(get('asset')).toHaveCount(3);
    await expect
      .poll(() =>
        get('asset')
          .first()
          .evaluate((el) => el.clientHeight),
      )
      .toBeGreaterThan(45);
    await get('shelf').click();
    await expect(get('asset')).toHaveCount(0);
    await get('shelf').click();
    await get('filter-pictures').click();
    await expect(get('asset')).toHaveCount(2);
    await get('cw').click();
    await expect(get('orientation')).toHaveText('Portrait');
    await page.locator('.source-review textarea').fill('Insert photos on the left for 2 seconds');
    await get('save').click();
    await expect(get('note')).toBeInViewport();
    await expect(get('asset').first()).toHaveAttribute('draggable', 'true');
    await get('asset').first().dragTo(get('note'));
    await expect(get('attached')).toHaveCount(1);
    await get('asset').last().dragTo(get('note'));
    await expect(get('attached')).toHaveCount(2);
    await get('attached').last().getByRole('button').click();
    await expect(get('attached')).toHaveCount(1);
    await page.reload();
    await expect(get('attached')).toHaveCount(1);
    await expect(get('orientation')).toHaveText('Portrait');
    await get('submit').click();
    await expect(get('photo-length')).toHaveValue('3');
    await get('op-mono').click();
    await expect(get('photo').locator('..')).toHaveCSS('filter', 'grayscale(1)');
    await get('save').click();
    await choose([clip]);
    await get('op-insert').click();
    await expect(get('video-inset')).toHaveJSProperty('muted', true);
    await get('save').click();
    await expect(get('note')).toHaveCount(2);
    await get('photo-motion').selectOption('pulse');
    await get('photo-length').fill('0');
    await expect(get('submit')).toBeDisabled();
    await get('photo-length').fill('1.5');
    await get('submit').click();
    await expect(get('row-2')).toHaveAttribute('aria-current', 'true');
    await get('reject').click();
    await get('row-2').click();
    await get('undo-reject').click();
    await get('reject').click();
    await expect(get('save-all')).toContainText('2 clips separately', { timeout: 30000 });
    await get('row-0').click();
    await expect.poll(() => get('video').evaluate((v: HTMLVideoElement) => v.videoHeight)).toBe(320);
    await expect.poll(() => get('video').evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(5, 1);
    await get('row-1').click();
    await expect.poll(() => get('video').evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(1.5, 1);
    await choose([clip]);
    await get('new').click();
    await expect(get('asset')).toHaveCount(1);
    await get('submit').click();
    await expect(get('save-all')).toBeVisible();
    await choose([root]);
    await get('archive').click();
    await expect(get('pack-batch')).toHaveCount(2);
    await get('pack-batch').last().check();
    await get('pack').click();
    await expect(get('saved')).toContainText('Archive verified');
    await expect(get('asset')).toHaveCount(3);
    await expect(get('note')).toHaveCount(0);
    const folder = path.join(
      root,
      fs.readdirSync(root).find((f) => f.startsWith('Reelfold-'))!,
    );
    expect(fs.readdirSync(path.join(folder, 'Selected'))).toHaveLength(3);
    expect(fs.statSync(path.join(folder, 'Originals.zip')).size).toBeGreaterThan(0);
    expect(fs.readFileSync(pic).equals(fs.readFileSync(extra))).toBe(true);
  } finally {
    await closeApp(app);
  }
});

test('dictation starts on press and stops once on a second click or release outside', async () => {
  const { root, files, app } = await reviewApp(2, true);
  try {
    const { page, get, seek } = await openReview(app, files);
    const gate = path.join(root, 'home', 'hold-dictation');
    fs.mkdirSync(path.dirname(gate), { recursive: true });
    fs.writeFileSync(gate, '');
    const button = page.getByTestId('learning-dictate');
    await seek(1);
    await button.click();
    await expect(button).toHaveAttribute('aria-pressed', 'true');
    await expect(button).toContainText('0:01');
    await expect(get('row-1')).toBeDisabled();
    await button.click();
    await expect(get('note')).toContainText('0:01.0');
    await expect(get('transcribing')).toBeVisible();
    await expect.poll(() => get('video').evaluate((v: HTMLVideoElement) => !v.paused)).toBe(true);
    await get('asset').last().click();
    await expect(get('note')).toHaveCount(0);
    await seek(2);
    await button.hover();
    await page.mouse.down();
    await expect(button).toContainText('Release');
    await page.mouse.move(10, 10);
    await page.mouse.up();
    await expect(get('note')).toContainText('0:02.0');
    await expect(get('transcribing')).toBeVisible();
    await seek(3);
    const input = page.locator('.source-review textarea');
    await input.fill('My typed edit');
    await get('save').click();
    await expect(get('note')).toHaveCount(2);
    await input.fill('Next draft');
    await page.reload();
    await expect(get('transcribing')).toHaveCount(1);
    fs.unlinkSync(gate);
    await expect(get('note').first()).toContainText('Freeze here');
    await expect(get('note').first()).toContainText('0:02.0');
    await expect(get('note').last()).toContainText('My typed edit');
    await expect(input).toHaveValue('Next draft');
    await get('row-0').click();
    await expect(get('note')).toHaveCount(1);
    await expect(get('note')).toContainText('0:01.0');
    await expect(get('note')).toContainText('Freeze here');
    await get('row-1').click();
    await expect(get('row-1')).toBeEnabled();
    await expect(button).toHaveAttribute('data-state', 'idle');
    // Releasing while the device is still opening must never start a late recording.
    await page.evaluate(() => {
      const devices = navigator.mediaDevices,
        get = devices.getUserMedia.bind(devices);
      devices.getUserMedia = async (options) => {
        const stream = await get(options);
        await new Promise((resolve) => setTimeout(resolve, 900));
        return stream;
      };
    });
    await button.hover();
    await page.mouse.down();
    await expect(button).toHaveAttribute('data-state', 'opening');
    await page.waitForTimeout(430);
    await page.mouse.up();
    await expect(button).toHaveAttribute('data-state', 'idle');
    await expect(get('note')).toHaveCount(2);
    expect(fs.readdirSync(path.join(root, 'home', 'recordings'))).toHaveLength(2);
    await page.evaluate(() => {
      navigator.mediaDevices.getUserMedia = async () => {
        throw new DOMException('Denied', 'NotAllowedError');
      };
    });
    await button.press('Enter');
    await expect(page.locator('.sr-voice [role=alert]')).toContainText('Microphone settings');
    await expect(get('row-1')).toBeEnabled();
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('switch from a thumbnail without adding an attachment, preserve scoped edits and playhead', async () => {
  const { root, files, app } = await reviewApp(3);
  try {
    const { page, get, movie, seek } = await openReview(app, files);
    const input = page.locator('.source-review textarea');
    await seek(1.3);
    await get('whole').click();
    await input.fill('Speed up 2x');
    await get('save').click();
    await expect(get('note')).toContainText('Whole clip');
    await expect(get('note')).toContainText('0:00.0 – 0:04.0');
    await seek(2.4);
    await input.fill('Freeze here');
    await get('asset').nth(1).click();
    await expect(get('row-1')).toHaveAttribute('aria-current', 'true');
    await expect(get('attached')).toHaveCount(0);
    await expect(get('note')).toHaveCount(0);
    await expect(input).toHaveValue('');
    await seek(1);
    await input.fill('Denoise the whole clip');
    await get('save').click();
    await expect(get('note')).toContainText('Whole clip');
    await get('queue-toggle').click();
    await get('asset').first().click();
    await expect(input).toHaveValue('Freeze here');
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(2.4, 1);
    await get('save').click();
    await expect(get('note')).toHaveCount(2);
    await expect(get('note').last()).toContainText('0:02.4');
    await get('asset').last().click();
    await get('add-here').first().click();
    await expect(get('attached')).toHaveCount(1);
    await get('asset').nth(1).click();
    await expect(get('note')).toHaveCount(1);
    await expect(get('note')).toContainText('Denoise');
    await get('asset').last().click();
    await expect(get('attached')).toHaveCount(1);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('Home sends only footage for review and receives the selected versions without starting a project', async () => {
  test.setTimeout(90000);
  const { app, files, root } = await reviewApp(2);
  try {
    const page = await app.firstWindow();
    await page.waitForURL(/^app:\/\/desk\//);
    const get = (id: string) => page.getByTestId(id);
    const script = path.join(root, 'notes.txt');
    fs.writeFileSync(script, 'Travel notes');
    await page.evaluate(async () => {
      await window.desk.setSettings({ lang: 'en' });
    });
    await page.reload();
    expect(await page.evaluate(async () => (await window.desk.engineInfo()).mode)).toBe('real');
    await expect(get('source-review')).toBeInViewport();
    await expect(get('home-import')).toBeInViewport();
    // Exercise the real composer. Writing sessionStorage while Home mounts can race its initial draft save.
    await app.evaluate(({ dialog }, paths) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: paths })) as typeof dialog.showOpenDialog;
    }, [files[0], script, files[1]]);
    await get('composer-input').fill('A short trip');
    await get('composer-attach').click();
    await get('add-files').click();
    await expect(get('composer-files').locator('.file')).toHaveCount(3);
    await expect(get('review-attached')).toContainText('(2)');
    await page.reload();
    await expect(get('composer-input')).toHaveValue('A short trip');
    await expect(get('review-attached')).toContainText('(2)');
    await get('review-attached').click();
    await expect(get('nav-review')).toHaveAttribute('aria-current', 'page');
    await expect(get('sr-asset')).toHaveCount(2);
    await expect.poll(() => get('sr-video').evaluate((v: HTMLVideoElement) => v.readyState)).toBeGreaterThan(0);
    await get('sr-op-freeze').click();
    await get('sr-save').click();
    await expect(get('sr-note')).toBeVisible();
    await get('sr-submit').click();
    await expect(get('sr-row-1')).toHaveAttribute('aria-current', 'true');
    await expect(get('sr-compose')).toHaveCount(0);
    await get('sr-home').click();
    await expect(get('source-review')).toContainText('Resume', { timeout: 30000 });
    await get('nav-review').click();
    await expect(get('sr-row-1')).toHaveAttribute('aria-current', 'true');
    await get('sr-reject').click();
    await expect(get('sr-compose')).toBeEnabled({ timeout: 30000 });
    await get('sr-compose').click();
    await expect(get('composer-input')).toHaveValue('A short trip');
    const attachments = get('composer-files').locator('.file');
    await expect(attachments).toHaveCount(2);
    await expect(attachments.nth(1)).toHaveAttribute('title', script);
    const rendered = await attachments.first().getAttribute('title');
    expect(rendered).toMatch(/\.mp4$/);
    expect(files).not.toContain(rendered);
    expect(fs.existsSync(rendered!)).toBe(true);
    await get('source-review').click();
    await get('sr-compose').click();
    await expect(attachments).toHaveCount(2);
    for (const f of files) expect(fs.existsSync(f)).toBe(true);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('choose a repeat strip and corner push, then render only after submitting', async () => {
  test.setTimeout(90000);
  const { files, app } = await reviewApp(1);
  try {
    const { page, get, seek } = await openReview(app, files);
    await seek(0);
    await get('more').selectOption('triptych');
    await get('save').click();
    await expect(page.locator('.sr-notes')).toContainText('Triptych');
    await seek(3);
    await get('more').selectOption('tilt');
    await page.getByRole('combobox', { name: 'Motion', exact: true }).selectOption('se');
    await get('save').click();
    await expect(page.locator('.sr-notes')).toContainText('Zoom to bottom right');
    await expect(page.locator('.sr-clip.done')).toHaveCount(0);
    await get('submit').click();
    await expect(get('again')).toBeVisible({ timeout: 50000 });
    await expect(page.locator('.sr-clip.done')).toHaveCount(1);
  } finally {
    await closeApp(app);
  }
});

test('tune a dictated-style correction in the same controls as manual effects', async () => {
  test.setTimeout(90000);
  const { root, files, app } = await reviewApp(2);
  try {
    const { page, get, seek } = await openReview(app, files);
    await seek(0.5);
    await page.locator('.source-review textarea').fill('全片逆时针旋转两度');
    await get('save').click();
    const hint = page.locator('.sr-hint');
    await expect(hint).toContainText('-2°');
    await hint.click();
    await expect(get('more')).toHaveValue('level');
    await get('amount').fill('-3.5');
    await expect(page.locator('.sr-guides')).toBeVisible();
    await expect(page.locator('.sr-center')).toHaveCSS('transform', /matrix/);
    await page.getByRole('combobox', { name: 'Motion', exact: true }).selectOption('levelPulse');
    await get('save').click();
    await expect(get('note')).toContainText('-3.5°');
    await expect(get('note')).toContainText('全片逆时针旋转两度');
    await expect(page.locator('.sr-guides')).toHaveCount(0);
    await seek(1);
    await page.locator('.source-review textarea').fill('窗户太亮，压高光百分之二十');
    await get('save').click();
    await expect(hint).toContainText('20%');
    await get('both').click();
    await get('more').selectOption('cool');
    await get('whole').click();
    await get('save').click();
    await get('row-1').click();
    await expect(get('note')).toHaveCount(0);
    await get('row-0').click();
    await expect(get('note')).toHaveCount(3);
    await expect(page.locator('.sr-clip.done')).toHaveCount(0);
    await get('submit').click();
    await expect(get('row-1')).toHaveAttribute('aria-current', 'true');
    await expect(page.locator('.sr-clip.done')).toHaveCount(1, { timeout: 50000 });
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('hold to scan, release to restore, then export a separate retimed pair', async () => {
  test.setTimeout(90000);
  const { root, files, app } = await reviewApp(2);
  try {
    const { page, get, movie, seek } = await openReview(app, files);
    const rate = () => movie.evaluate((v: HTMLVideoElement) => v.playbackRate);
    const paused = () => movie.evaluate((v: HTMLVideoElement) => v.paused);
    const time = () => movie.evaluate((v: HTMLVideoElement) => v.currentTime);
    await seek(0.25);
    await get('rate').selectOption('2');
    await movie.focus();
    await page.keyboard.press('ArrowRight');
    await expect.poll(time).toBeCloseTo(1.25, 1);
    await page.keyboard.press('ArrowLeft');
    await expect.poll(time).toBeCloseTo(0.25, 1);
    await page.keyboard.down('ArrowRight');
    await expect(get('boost')).toHaveText('4×');
    expect(await rate()).toBe(4);
    await expect.poll(paused).toBe(false);
    await page.keyboard.up('ArrowRight');
    await expect.poll(paused).toBe(true);
    expect(await rate()).toBe(2);
    await seek(0);
    await movie.evaluate((v: HTMLVideoElement) => v.play());
    await page.keyboard.down('ArrowLeft');
    await expect(get('boost')).toHaveText('0.5×');
    await page.keyboard.up('ArrowLeft');
    expect(await rate()).toBe(2);
    expect(await paused()).toBe(false);
    await seek(0);
    await page.keyboard.down('ArrowRight');
    await expect(get('boost')).toBeVisible();
    await page.evaluate(() => window.dispatchEvent(new Event('blur')));
    await page.keyboard.up('ArrowRight');
    await expect.poll(paused).toBe(true);
    expect(await rate()).toBe(2);
    await seek(1);
    await page.locator('.source-review textarea').focus();
    await page.keyboard.press('ArrowRight');
    expect(await time()).toBeCloseTo(1, 1);
    await get('rate').selectOption('4');
    await get('row-1').click();
    await seek(0);
    expect(await rate()).toBe(4);
    await get('row-0').click();
    await seek(1);
    expect(await rate()).toBe(4);
    await page.reload();
    await seek(0);
    await expect(get('rate')).toHaveValue('4');
    expect(await rate()).toBe(4);
    await page.keyboard.down('ArrowRight');
    await expect(get('boost')).toHaveText('8×');
    await page.keyboard.up('ArrowRight');
    expect(await rate()).toBe(4);
    await get('rate').selectOption('1');
    await expect(page.locator('.sr-jump')).toHaveCount(0);
    await get('op-speed').click();
    await expect(get('whole')).toHaveAttribute('aria-pressed', 'true');
    await get('speed-range').click();
    await expect(page.locator('.sr-ranges')).toBeVisible();
    await get('whole').click();
    await expect(page.locator('.sr-ranges')).toHaveCount(0);
    await get('speed-4').click();
    await expect(get('speed-4')).toHaveAttribute('aria-pressed', 'true');
    await get('save').click();
    await get('op-separate').click();
    await get('save').click();
    await expect(page.locator('.sr-jump')).toHaveCount(2);
    expect(await movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(4, 1);
    await get('submit').click();
    await expect(page.locator('.sr-clip.done')).toHaveCount(1, { timeout: 30000 });
    await get('row-0').click();
    await expect(get('track')).toBeVisible();
    await expect.poll(() => get('track').evaluate((a: HTMLAudioElement) => a.duration)).toBeCloseTo(1, 1);
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(1, 1);
    const out = path.join(root, 'export');
    fs.mkdirSync(out);
    await app.evaluate(({ dialog }, dir) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [dir] })) as typeof dialog.showOpenDialog;
    }, out);
    await get('save-one').click();
    await expect(get('saved')).toContainText('2 files');
    expect(fs.readdirSync(out).sort()).toEqual(['Vlog-1 - v1.m4a', 'Vlog-1 - v1.mp4']);
    await get('row-1').click();
    await get('submit').click();
    await expect(get('save-all')).toContainText('2 clips separately');
    await get('save-all').click();
    await expect(get('saved')).toContainText('3 files');
    expect(fs.readdirSync(out).sort()).toEqual([
      'Vlog-1 - v1 (2).m4a', 'Vlog-1 - v1 (2).mp4', 'Vlog-1 - v1.m4a', 'Vlog-1 - v1.mp4', 'Vlog-2.mp4',
    ]);
  } finally {
    await closeApp(app);
  }
});

test('review an edited cut at the playhead, resume notes and open an independent result', async () => {
  test.setTimeout(120000);
  const { root, files, app } = await reviewApp(1);
  try {
    const { page, get, movie, seek } = await openReview(app, files);
    await seek(0);
    await get('rate').selectOption('2');
    await get('op-separate').click();
    await get('save').click();
    await get('submit').click();
    await expect(get('editor')).toBeVisible({ timeout: 30000 });
    await get('editor').click();
    const button = page.getByTestId('flow-review-cut');
    await expect(button).toBeEnabled({ timeout: 30000 });
    const first = page.url();
    const player = page.getByTestId('player-video').first();
    await expect(page.getByTestId('speed').first()).toHaveValue('2');
    await expect.poll(() => player.evaluate((v: HTMLVideoElement) => v.readyState)).toBeGreaterThan(0);
    await player.evaluate((v: HTMLVideoElement) => v.pause());
    await page.keyboard.down('ArrowRight');
    await expect(page.getByTestId('player-boost')).toHaveText('4×');
    await page.keyboard.up('ArrowRight');
    await expect.poll(() => player.evaluate((v: HTMLVideoElement) => [v.playbackRate, v.paused])).toEqual([2, true]);
    await player.evaluate((v: HTMLVideoElement) => { v.currentTime = 1; });
    await button.click();
    await expect(get('back-project')).toBeVisible();
    await expect(get('rate')).toHaveValue('2');
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(1, 1);
    await get('op-speed').click();
    await get('speed-2').click();
    await get('save').click();
    await expect(page.locator('.sr-jump')).toHaveCount(1);
    await get('back-project').click();
    await expect(page).toHaveURL(first);
    await button.click();
    await expect(page.locator('.sr-jump')).toHaveCount(1);
    await get('submit').click();
    await expect(get('editor')).toBeVisible({ timeout: 30000 });
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(2, 1);
    await get('editor').click();
    await expect(button).toBeEnabled({ timeout: 30000 });
    expect(page.url()).not.toBe(first);
    await expect.poll(() => player.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(2, 1);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('Home and review keep a large mixed selection through editing the last clip', async () => {
  test.setTimeout(120000);
  const { root, files, app } = await reviewApp(2);
  try {
    const photos = Array.from({ length: 201 }, (_, i) => path.join(root, 'Frame-' + i + '.png'));
    execFileSync('ffmpeg', ['-v', 'error', '-i', files[0], '-frames:v', '1', '-vf', 'scale=64:36', photos[0]]);
    for (const file of photos.slice(1)) fs.copyFileSync(photos[0], file);
    const page = await app.firstWindow();
    await page.waitForURL(/^app:\/\/desk\//);
    await page.reload();
    const get = (id: string) => page.getByTestId(id);
    const pick = (paths: string[]) => app.evaluate(({ dialog }, paths) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: paths })) as typeof dialog.showOpenDialog;
    }, paths);
    expect(await page.evaluate(async () => (await window.desk.engineInfo()).mode)).toBe('real');
    await pick([...photos, files[0]]);
    await get('composer-attach').click();
    await get('add-files').click();
    await expect(get('composer-files-summary')).toContainText('202');
    await expect(get('composer-file')).toHaveCount(0);
    await expect(get('review-attached')).toContainText('202');
    await get('review-attached').click();
    await expect(get('sr-loading').locator('progress')).toHaveAttribute('max', '202');
    await expect(get('sr-asset')).toHaveCount(202, { timeout: 30000 });
    await expect(get('sr-row-201')).toContainText('Vlog-1.mp4');
    // Re-select the photos with another video. Only the new file should be appended.
    await pick([...photos, files[1]]);
    await get('sr-add').click();
    await expect(get('sr-asset')).toHaveCount(203, { timeout: 30000 });
    await get('sr-row-202').click();
    await expect(get('sr-row-202')).toContainText('Vlog-2.mp4');
    await expect.poll(() => get('sr-video').evaluate((v: HTMLVideoElement) => v.readyState)).toBeGreaterThan(0);
    await get('sr-op-freeze').click();
    await get('sr-save').click();
    await get('sr-submit').click();
    await expect(get('sr-row-202')).toHaveClass(/done/, { timeout: 30000 });
    await page.reload();
    await expect(get('sr-asset')).toHaveCount(203, { timeout: 15000 });
    await expect(get('sr-row-202')).toHaveClass(/done/);
    await expect(get('sr-row-201')).toHaveClass(/open/);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('both review rails reach the bottom and scroll independently', async () => {
  const { root, files, app } = await reviewApp(24);
  try {
    const { page, get } = await openReview(app, files);
    await expect(get('row-23')).toBeAttached();
    for (const [width, height] of [[1512, 949], [1280, 760]]) {
      await page.setViewportSize({ width, height });
      const rails = page.locator('.sr-rail, .source-review aside');
      await expect.poll(() => rails.evaluateAll(nodes => nodes.map(n =>
        Math.round(innerHeight - n.getBoundingClientRect().bottom)))).toEqual([8, 8]);
      await get('row-23').scrollIntoViewIfNeeded();
      await expect(get('row-23')).toBeInViewport();
      await expect(get('shelf')).toBeInViewport();
    }
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('drag playhead, trim both edges, move selection, level and resize', async () => {
  test.setTimeout(100000);
  const { root, files, app } = await reviewApp(3);
  try {
    const { page, get, movie, seek } = await openReview(app, files);
    await page.setViewportSize({ width: 1512, height: 949 });
    await seek(0);
    const drag = async (id: string, dx: number, dy = 0) => {
      const b = (await get(id).boundingBox())!;
      const x = b.x + b.width / 2, y = b.y + b.height / 2;
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x + dx, y + dy, { steps: 8 });
      await page.mouse.up();
    };
    const width = (await get('timeline').boundingBox())!.width;
    await drag('head', width / 4);
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(1, 1);
    await get('more').selectOption('level');
    await drag('roll', -36);
    await expect(get('amount')).toHaveValue('-3.6');
    await expect(page.locator('.sr-center')).toHaveCSS('transform', /matrix/);
    // Straightening starts on the entire clip, independent of the playhead.
    await expect(get('input-start')).toHaveValue('0');
    await expect(get('input-end')).toHaveValue('4');
    await drag('grip-start', width * 3 / 8);
    await expect.poll(async () => Number(await get('input-start').inputValue())).toBeCloseTo(1.5, 1);
    await drag('grip-end', -width / 8);
    await expect.poll(async () => Number(await get('input-end').inputValue())).toBeCloseTo(3.5, 1);
    await drag('move', -width / 4);
    expect(Number(await get('input-start').inputValue())).toBeCloseTo(0.5, 1);
    expect(Number(await get('input-end').inputValue())).toBeCloseTo(2.5, 1);
    await get('save').click();
    await expect(get('note')).toContainText('-3.6°');
    const before = (await page.locator('.sr-rail').boundingBox())!.width;
    await drag('split-left', 45);
    expect((await page.locator('.sr-rail').boundingBox())!.width).toBeGreaterThan(before + 35);
    const side = (await page.locator('.source-review aside').boundingBox())!.width;
    await drag('split-right', -50);
    expect((await page.locator('.source-review aside').boundingBox())!.width).toBeGreaterThan(side + 40);
    const shelf = page.locator('.sr-shelf');
    const height = (await shelf.boundingBox())!.height;
    await drag('split-shelf', 0, -70);
    expect((await shelf.boundingBox())!.height).toBeGreaterThan(height + 50);
    await get('row-1').click();
    expect((await shelf.boundingBox())!.height).toBeGreaterThan(height + 50);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('pause to type, switch clips and return to the anchored draft without rendering', async () => {
  const { root, files, app } = await reviewApp(2);
  try {
    const { page, get, movie, seek } = await openReview(app, files);
    await seek(0);
    await get('rate').selectOption('1.5');
    await get('play').click();
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeGreaterThan(0);
    await get('play').click();
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
    await seek(1.5);
    await get('point').click();
    const box = page.locator('.sr-compose textarea');
    await expect(box).toBeFocused();
    await box.fill('Keep this view');
    await get('row-1').click();
    await expect(box).toBeEmpty();
    await seek(0.5);
    await get('op-ai').click();
    await expect(box).toBeFocused();
    await get('row-0').click();
    await expect(box).toHaveValue('Keep this view');
    await expect(get('point')).toContainText('0:01.5');
    await expect(get('note')).toHaveCount(0);
    await expect(get('row-0')).toHaveClass(/open/);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('exclude from the current clip header and restore its unfinished edit', async () => {
  const { root, files, app } = await reviewApp(2);
  try {
    const { page, get, seek } = await openReview(app, files);
    await seek(1.51);
    await get('op-cut').click();
    await get('one-frame').click();
    const header = page.locator('.sr-clip-header');
    await expect(header).toContainText('Vlog-1.mp4');
    for (const width of [1512, 1120]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(header.getByRole('button', { name: 'Exclude clip' })).toBeInViewport();
      await expect(get('reject')).toBeEnabled();
      await expect.poll(() => header.evaluate(h => {
        const name = h.querySelector('b')!.getBoundingClientRect();
        const button = h.querySelector('.sr-reject')!.getBoundingClientRect();
        return name.right <= button.left && name.top < button.bottom && name.bottom > button.top &&
          button.right <= h.getBoundingClientRect().right + 1;
      })).toBe(true);
    }
    await get('reject').click();
    await expect(get('row-1')).toHaveAttribute('aria-current', 'true');
    await expect(get('row-0')).toHaveClass(/rejected/);
    await expect(get('asset')).toHaveCount(1);
    await get('row-0').click();
    await header.getByRole('button', { name: 'Restore to batch' }).click();
    await expect(get('asset')).toHaveCount(2);
    await expect(get('input-start')).toHaveValue('1.5');
    await expect(get('input-end')).toHaveValue('1.533333');
    await expect(get('note')).toHaveCount(0);
    expect(fs.existsSync(files[0])).toBe(true);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('local adjustment choices keep single-frame and short-range edits pending', async () => {
  const { root, files, app } = await reviewApp(1);
  try {
    const { get, page, seek } = await openReview(app, files);
    await seek(1.51);
    await get('advice').locator('summary').click();
    for (const action of ['brighter', 'darker', 'smooth', 'right', 'fasterHere', 'slowerHere', 'triptych', 'cut']) {
      await get('quick-' + action).click();
      await expect(get('input-start')).toHaveValue(/^1\.5/);
      if (['brighter', 'darker', 'smooth', 'right'].includes(action)) {
        await expect(get('input-end')).toHaveValue('1.533333');
      } else {
        await expect(get('input-end')).toHaveValue('4');
      }
      await expect(get('save')).toBeEnabled();
      await page.locator('.sr-compose').getByRole('button', { name: 'Cancel' }).click();
      await expect(get('note')).toHaveCount(0);
    }
    await get('quick-photoIdea').click();
    await expect(get('save')).toBeDisabled();
    await page.locator('.sr-compose').getByRole('button', { name: 'Cancel' }).click();
    await page.locator('.sr-compose textarea').fill('这一帧有手');
    await get('save').click();
    await get('repair-left').click();
    await expect(get('input-end')).toHaveValue('1.533333');
    await page.locator('.sr-compose').getByRole('button', { name: 'Cancel' }).click();
    await expect(get('note')).toContainText('这一帧有手');
    await get('repair-right').click();
    await get('save').click();
    await expect(get('note')).toHaveCount(1);
    await expect(get('note')).toContainText('0:01.500');
    await expect(get('note')).toContainText('0:01.533');
    await expect(get('row-0')).toHaveClass(/open/);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('select exactly one frame without immediately scheduling a cut', async () => {
  const { root, files, app } = await reviewApp(1);
  try {
    const { get, seek } = await openReview(app, files);
    await seek(1.51);
    await get('op-cut').click();
    await get('one-frame').click();
    await expect(get('input-start')).toHaveValue('1.5');
    await expect(get('input-end')).toHaveValue('1.533333');
    await expect(get('note')).toHaveCount(0);
    await get('save').click();
    await expect(get('note')).toContainText('0:01.500');
    await expect(get('row-0')).toHaveClass(/open/);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('protect the original, compare two branches and undo removal', async () => {
  const { root, files, app } = await reviewApp(1);
  try {
    const { get, page, seek, movie } = await openReview(app, files);
    await expect(get('analysis')).toContainText('120', { timeout: 20000 });
    await seek(3);
    await get('cut').click();
    await expect(get('budget')).toHaveAttribute('data-large', 'true');
    await get('submit').click();
    await expect(get('submit')).toContainText('Confirm large cut');
    await get('submit').click();
    await expect(get('restart')).toBeVisible({ timeout: 20000 });
    await get('restart').click();
    // The old one-second result can still accept a seek before the new video mounts.
    await expect(get('cut')).toBeVisible();
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(4, 1);
    await seek(1);
    await get('cut').click();
    await get('submit').click();
    await expect(get('restart')).toBeVisible({ timeout: 20000 });
    await get('compare').selectOption('1');
    await expect(page.locator('.sr-screen video').first()).toBeVisible();
    await expect(page.locator('.sr-screen')).toContainText('By elapsed time');
    await get('discard-version').click();
    await expect(get('undo-discard')).toBeVisible();
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(1, 1);
    await get('undo-discard').click();
    await get('compare').selectOption('2');
    await get('restore').click();
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(3, 1);
    await get('undo-version').click();
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(1, 1);
    expect(fs.existsSync(files[0])).toBe(true);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('shortlist ranges without cutting footage, replay and keep each clip separate', async () => {
  const { root, files, app } = await reviewApp(2);
  try {
    const { page, get, movie, seek } = await openReview(app, files);
    await get('rate').selectOption('1.5');
    const range = async (start: number, end: number) => {
      await seek(start);
      await page.keyboard.press('i');
      await seek(end);
      await page.keyboard.press('o');
      await get('candidate').click();
    };
    await range(.2, .65);
    await range(1, 1.4);
    await range(1.7, 2.01);
    const list = get('shortlist').locator('.sr-range-list button');
    await expect(list).toHaveCount(3);
    await get('row-1').click();
    await expect(get('shortlist')).toHaveCount(0);
    await get('row-0').click();
    await expect(list).toHaveCount(3);
    await movie.evaluate((v: HTMLVideoElement) => {
      v.dataset.seeks = '';
      v.addEventListener('seeking', () => { v.dataset.seeks += v.currentTime.toFixed(3) + ','; });
    });
    await get('play-ranges').click();
    await expect(get('shortlist')).toContainText('Finished');
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(2.009, 3);
    expect(await movie.evaluate((v: HTMLVideoElement) => v.paused && v.playbackRate === 1.5)).toBe(true);
    await expect(movie).toHaveAttribute('data-seeks', /0.200,1.000,1.700,2.009/);
    await get('rate').selectOption('0.25');
    await get('play-ranges').click();
    await page.keyboard.press('k');
    await expect(list.first()).toHaveAttribute('data-verdict', 'keep');
    await page.keyboard.press('s');
    await expect(list.nth(1)).toHaveAttribute('data-verdict', 'skip');
    await page.keyboard.press('p');
    await expect(list.nth(1)).toHaveAttribute('aria-pressed', 'true');
    await page.keyboard.press('Escape');
    await list.last().click();
    await page.keyboard.press('k');
    await expect(get('shortlist')).toContainText('Finished');
    await expect(get('play-kept')).toContainText('2');
    await get('play-kept').click();
    await page.keyboard.press('k');
    await expect(list.last()).toHaveAttribute('aria-pressed', 'true');
    await page.keyboard.press('p');
    await expect(list.first()).toHaveAttribute('aria-pressed', 'true');
    await page.keyboard.press('Escape');
    await get('rate').selectOption('1.5');
    await movie.evaluate((v: HTMLVideoElement) => { v.dataset.seeks = ''; });
    await get('play-kept').click();
    await expect(get('shortlist')).toContainText('Finished');
    // A stalled decoder may seek to its current frame, but never into
    // the skipped interval. The three boundary seeks must be exact.
    const seeks = await movie.evaluate((v: HTMLVideoElement) => v.dataset.seeks!.split(',').filter(Boolean).map(Number));
    expect(seeks[0]).toBe(.2);
    expect(seeks).toContain(1.7);
    expect(seeks.at(-1)).toBe(2.009);
    expect(seeks.every((t,i) => (!i || t >= seeks[i-1]) && (t <= .65 || t >= 1.7))).toBe(true);
    expect(await movie.evaluate((v: HTMLVideoElement) => v.paused && v.playbackRate === 1.5)).toBe(true);
    await expect(get('note')).toHaveCount(0);
    expect(await movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(4, 1);
    if (process.env.SHARE_SHOTS) await page.screenshot({path: path.join(process.env.SHARE_SHOTS,'ranges.png')});
  } finally {
    await closeApp(app);
  }
  const reopened = await launchReview(root);
  try {
    const page = await reopened.firstWindow();
    await page.waitForURL(/^app:\/\/desk\//);
    await page.evaluate(() => (location.hash = '#/source-review'));
    await expect(page.getByTestId('sr-play-kept')).toContainText('2', { timeout: 15000 });
    await expect(page.getByTestId('sr-shortlist').locator('[data-verdict=skip]')).toHaveCount(1);
    await expect(page.getByTestId('sr-note')).toHaveCount(0);
  } finally {
    await closeApp(reopened);
    removeReviewFixture(root);
  }
});

test('play only the chosen 15 seconds of a 48 second interview at 1.5x', async () => {
  const { root, files, app } = await reviewApp(1, false, 48);
  try {
    const { page, get, movie, seek } = await openReview(app, files);
    await get('rate').selectOption('1.5');
    for (const [start, end] of [[5, 9], [20, 24], [40, 47]]) {
      await seek(start);
      await page.keyboard.press('i');
      await seek(end);
      await page.keyboard.press('o');
      await get('candidate').click();
    }
    await movie.evaluate((v: HTMLVideoElement) => {
      v.dataset.seeks = '';
      v.addEventListener('seeking', () => { v.dataset.seeks += v.currentTime.toFixed(3) + ','; });
    });
    const start = Date.now();
    await get('play-ranges').click();
    await expect(get('shortlist')).toContainText('Finished', {timeout: 20000});
    console.log('Shortlist playback (ms)', Date.now() - start);
    await expect(movie).toHaveAttribute('data-seeks', /5.000,20.000,40.000,46.999/);
    expect(await movie.evaluate((v: HTMLVideoElement) => v.paused && v.playbackRate === 1.5 && v.duration >= 48)).toBe(true);
    await expect(get('note')).toHaveCount(0);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('distinguish matching filenames in the queue, clip title and copied notes after reload', async () => {
  const { root, files, app } = await reviewApp(2);
  try {
    const clips = files.map((file, i) => {
      const dir = path.join(root, 'camera-' + i);
      fs.mkdirSync(dir);
      const target = path.join(dir, '001.mp4');
      fs.renameSync(file, target);
      return target;
    });
    const { page, get, seek } = await openReview(app, clips.slice(0, 1));
    await expect(get('row-0').locator('b')).toHaveText('001.mp4');
    await app.evaluate(({ dialog }, paths) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: paths })) as typeof dialog.showOpenDialog;
    }, clips.slice(1));
    await get('add').click();
    await expect(get('row-1').locator('b')).toHaveText('#2 · 001.mp4');
    await app.evaluate(({ clipboard }) => {
      clipboard.writeText = async (text: string) => { process.env.TEST_REVIEW_COPY = text; };
    });
    const copy = async () => {
      await app.evaluate(() => { delete process.env.TEST_REVIEW_COPY; });
      await get('copy-notes').click();
      const read = () => app.evaluate(() => process.env.TEST_REVIEW_COPY);
      await expect.poll(read).toBeTruthy();
      return read();
    };
    const sheets = [];
    for (const i of [0, 1]) {
      await get('row-' + i).click();
      await expect(get('row-' + i)).toHaveAttribute('aria-current', 'true');
      await seek(1);
      await page.locator('.source-review textarea').fill('Hold here');
      await get('save').click();
      await expect(get('copy-notes')).toBeVisible();
      sheets.push(await copy());
    }
    expect(sheets).toEqual([
      '#1 · 001.mp4 · Original\n0:01.0 — Hold here',
      '#2 · 001.mp4 · Original\n0:01.0 — Hold here',
    ]);
    await page.reload();
    for (const i of [1, 0]) {
      const tile = get('row-' + i);
      const label = '#' + (i + 1) + ' · 001.mp4';
      await expect(tile.locator('b')).toHaveText(label);
      await tile.click();
      await expect(page.locator('.sr-clip-header b')).toHaveText(label);
      expect(await copy()).toBe(sheets[i]);
    }
    await get('reject').click();
    await expect(get('row-0')).toHaveClass(/rejected/);
    await expect(get('row-1').locator('b')).toHaveText('#2 · 001.mp4');
    await get('row-0').click();
    await get('undo-reject').click();
    await expect(get('row-0')).not.toHaveClass(/rejected/);
    await get('row-0').click();
    expect(await copy()).toBe(sheets[0]);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('copy timed review notes without exposing local directories', async () => {
  const { root, files, app } = await reviewApp(1);
  try {
    const { page, get, seek } = await openReview(app, files);
    await seek(1);
    await page.locator('.source-review textarea').fill('Keep the menu opening');
    await get('save').click();
    await expect(get('copy-notes')).toBeVisible();
    // Keep the system clipboard untouched in the isolated test app.
    await app.evaluate(({ clipboard }) => {
      clipboard.writeText = async (text: string) => { process.env.TEST_REVIEW_COPY = text; };
    });
    await get('copy-notes').click();
    await expect.poll(() => app.evaluate(() => process.env.TEST_REVIEW_COPY))
      .toBe('Vlog-1.mp4 · Original\n0:01.0 — Keep the menu opening');
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('batch context follows the next clip while narration stays at its own frame', async () => {
  const { root, files, app } = await reviewApp(2);
  try {
    const { get, seek, movie } = await openReview(app, files);
    await seek(1.25);
    await expect(get('resolution')).toHaveText('480 × 270');
    const open = () => get('story').locator('summary').click();
    await open();
    await get('topic').fill('Walking tour');
    await get('references').fill('Check the date on the plaque');
    await get('narration').fill('At the entrance');
    await get('save-story').click();
    await expect(get('story-cue')).toHaveCount(1);
    await get('row-1').click();
    await open();
    await expect(get('topic')).toHaveValue('Walking tour');
    await expect(get('story-cue')).toHaveCount(0);
    await get('row-0').click();
    await open();
    await seek(2);
    await get('story-cue').click();
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(1.25, 2);
    await expect(get('narration')).toHaveValue('At the entrance');
    await expect(get('note')).toHaveCount(0);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('find a timed note, audition independently and insert only the adjusted range', async () => {
  const { root, files, app } = await reviewApp(2);
  try {
    const { page, get, movie, seek } = await openReview(app, files);
    await seek(2);
    await get('story').locator('summary').click();
    await get('narration').fill('Christmas market');
    await get('save-story').click();
    await expect(get('story-cue')).toHaveCount(1);
    await get('row-1').click();
    await seek(1);
    await get('find').click();
    await page.getByRole('searchbox').fill('MARKET');
    await get('hit').click();
    await expect.poll(() => get('audition').evaluate((v: HTMLVideoElement) => v.currentTime)).toBeGreaterThan(.5);
    await get('find-start').fill('1.25');
    await get('find-end').fill('2');
    await get('row-0').click();
    await expect(get('find-start')).toHaveValue('1.25');
    await get('row-1').click();
    await expect(get('find-end')).toHaveValue('2');
    await get('attach-span').click();
    expect(await movie.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeCloseTo(1, 2);
    await expect(get('note')).toHaveCount(0);
    await get('save').click();
    await expect(get('note')).toHaveCount(1);
    await page.reload();
    await expect(get('note')).toContainText('Vlog-1.mp4');
    await get('submit').click();
    await expect(page.locator('.sr-clip.done')).toHaveCount(1, { timeout: 30000 });
    await get('row-1').click();
    await expect.poll(() => movie.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(4.75, 1);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});

test('search opt-in batches by corrected dialogue, extend both sides and drag to a note', async () => {
  const { root, files, app } = await reviewApp(2);
  try {
    await openReview(app, [files[0]]);
    await expect((await app.firstWindow()).getByTestId('sr-row-0')).toBeVisible();
  } finally { await closeApp(app); }
  const store = path.join(root, 'profile', 'engine-data', 'source-review');
  const db = path.join(store, 'batches.json');
  const data = JSON.parse(fs.readFileSync(db, 'utf8'));
  const v = data.batches[0].rows[0].versions[0];
  const key = 'a'.repeat(40);
  v.scan = { state: 'ready', hints: [], analysis: { frames: 120, audioSeconds: 4, asr: 'ready', transcript: key } };
  v.corrections = { 1: { key, original: 'wrong', text: 'Nice market' } };
  const lines = ['At', 'wrong', 'today'].map((text, i) => ({ text, start: i+.25, end: i+1 }));
  fs.mkdirSync(path.join(store, 'transcripts'), { recursive: true });
  fs.writeFileSync(path.join(store, 'transcripts', key + '.json'), JSON.stringify(lines));
  fs.writeFileSync(db, JSON.stringify(data));
  const reopened = await launchReview(root);
  try {
    const page = await reopened.firstWindow();
    await page.waitForURL(/^app:\/\/desk\//);
    await page.evaluate(() => (location.hash = '#/source-review'));
    const get = (id: string) => page.getByTestId('sr-' + id);
    await reopened.evaluate(({ dialog }, paths) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: paths })) as typeof dialog.showOpenDialog;
    }, [files[1]]);
    await get('new').click();
    await expect(get('row-0')).toContainText('Vlog-2');
    await page.locator('.sr-compose textarea').fill('Insert a clip here');
    await get('save').click();
    await get('find').click();
    await page.getByRole('searchbox').fill('market');
    await expect(get('hit')).toHaveCount(0);
    await page.locator('.sr-find summary').first().click();
    await page.locator('.sr-find input[type=checkbox]:enabled').check();
    await expect(get('hit')).toContainText('Corrected');
    await get('hit').click();
    await page.getByText('+ Previous line').click();
    await page.getByText('+ Next line').click();
    await expect(get('find-start')).toHaveValue('0.25');
    await expect(get('find-end')).toHaveValue('3');
    await get('attach-span').dragTo(get('note'));
    await expect(get('attached')).toHaveCount(1);
    await get('submit').click();
    await expect(page.locator('.sr-clip.done')).toHaveCount(1, { timeout: 30000 });
    await expect.poll(() => get('video').evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(6.75, 1);
  } finally {
    await closeApp(reopened);
    removeReviewFixture(root);
  }
});

test('saved ranges survive reload, play in sequence and export as separate files', async () => {
  const { root, files, app } = await reviewApp(2);
  try {
    const { page, get, seek } = await openReview(app, files);
    for (const i of [0,1]) {
      await get('row-'+i).click();
      await seek(2);
      await get('story').locator('summary').click();
      await get('narration').fill('Market '+i);
      await get('save-story').click();
      await expect(get('story-cue')).toHaveCount(1);
    }
    await get('find').click();
    await page.getByRole('searchbox').fill('market');
    for (const i of [0,1]) {
      await get('hit').nth(i).click();
      await get('find-start').fill('1');
      await get('find-end').fill(String(i+2));
      await get('keep-select').click();
      await expect(get('keep-select')).toBeDisabled();
      await get('back-find').click();
    }
    await page.reload();
    await get('find').click();
    await expect(get('selects').locator('.sr-select')).toHaveCount(2);
    await get('listen-selects').click();
    await expect(get('back-find')).toContainText('2/2');
    await expect(get('audition')).toHaveCount(0, { timeout: 8000 });
    const output = path.join(root,'exports');
    fs.mkdirSync(output);
    await app.evaluate(({ dialog }, folder) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [folder] })) as typeof dialog.showOpenDialog;
    }, output);
    fs.renameSync(files[1], files[1]+'.moved');
    await get('export-selects').click();
    await expect(get('export-selects')).toContainText('Retry', { timeout: 15000 });
    fs.renameSync(files[1]+'.moved',files[1]);
    const retry = path.join(root,'retry');
    fs.mkdirSync(retry);
    await app.evaluate(({ dialog }, folder) => {
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [folder] })) as typeof dialog.showOpenDialog;
    }, retry);
    await get('export-selects').click();
    await expect(get('selects')).toContainText('Saved 2 files', { timeout: 15000 });
    for (const [i,folder] of [output,retry].entries()) {
      const results = fs.readdirSync(folder);
      expect(results).toHaveLength(1);
      const f = results[0];
      expect(f).toContain('Market '+i);
      const duration = execFileSync('ffprobe', ['-v','error','-show_entries','format=duration','-of','csv=p=0',path.join(folder,f)]);
      expect(Number(duration)).toBeCloseTo(i+1, 1);
    }
    await expect(get('note')).toHaveCount(0);
    await expect(page.locator('.sr-clip.done')).toHaveCount(0);
  } finally {
    await closeApp(app);
    removeReviewFixture(root);
  }
});
