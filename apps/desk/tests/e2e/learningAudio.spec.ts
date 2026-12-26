// Native Electron tab audio, without Chromium's fake media devices or OS desktop capture.
import { _electron as electron, expect, test } from '@playwright/test';
import { buildSync } from 'esbuild';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { closeApp } from './closeApp';

test('material playback audio is captured from this app, without system loopback', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'reelfold-material-audio-'));
  const main = path.join(dir, 'main.cjs');
  const output = path.join(dir, 'material.webm');
  // Import the actual product handler. Only the picker source is the test window itself.
  const recorder = path.resolve(import.meta.dirname, '../../src/main/recorder.ts');
  const html = `<button id="record">Record test sound</button><div id="state"></div><script>
    document.querySelector('#record').onclick = async () => {
      try {
        const ctx = new AudioContext(); await ctx.resume();
        const oscillator = ctx.createOscillator(); oscillator.frequency.value = 500;
        const gain = ctx.createGain(); gain.gain.value = 0.1;
        oscillator.connect(gain).connect(ctx.destination); oscillator.start();
        const stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true });
        if (!stream.getAudioTracks().length) throw new Error('No app audio track');
        const chunks = []; const rec = new MediaRecorder(stream, { mimeType: 'video/webm;codecs=vp9,opus' });
        rec.ondataavailable = e => chunks.push(e.data);
        rec.onstop = async () => {
          await window.fixture.save(new Uint8Array(await new Blob(chunks).arrayBuffer()));
          stream.getTracks().forEach(t => t.stop()); oscillator.stop(); await ctx.close();
          document.querySelector('#state').textContent = 'Saved';
        };
        rec.start(); setTimeout(() => rec.stop(), 2200);
      } catch (e) { document.querySelector('#state').textContent = String(e); }
    };
  </script>`;
  fs.writeFileSync(path.join(dir, 'page.html'), html);
  fs.writeFileSync(path.join(dir, 'preload.cjs'), `const {contextBridge,ipcRenderer}=require('electron'); contextBridge.exposeInMainWorld('fixture',{save:b=>ipcRenderer.invoke('save',b)});`);
  buildSync({ stdin: { contents: `
    import { app, BrowserWindow, ipcMain } from 'electron';
    import fs from 'node:fs';
    import { installDisplayMedia, ScreenPick, FAKE_SCREEN_ID } from ${JSON.stringify(recorder)};
    app.setPath('userData', ${JSON.stringify(path.join(dir, 'profile'))});
    app.whenReady().then(async () => {
      const win = new BrowserWindow({show:false, webPreferences:{preload:${JSON.stringify(path.join(dir, 'preload.cjs'))}, backgroundThrottling:false}});
      win.webContents.session.setPermissionCheckHandler(() => true);
      win.webContents.session.setPermissionRequestHandler((wc,p,cb) => cb(true));
      const pick = new ScreenPick(); pick.arm(FAKE_SCREEN_ID, Date.now(), true);
      installDisplayMedia(win.webContents.session, {flag:()=>true,pick,fakeMedia:true});
      ipcMain.handle('save',(e,b)=>fs.writeFileSync(${JSON.stringify(output)},b));
      await win.loadFile(${JSON.stringify(path.join(dir, 'page.html'))});
    });`, resolveDir: path.resolve(import.meta.dirname, '../..'), loader: 'ts' }, platform: 'node', format: 'cjs', bundle: true, external: ['electron'], outfile: main });
  const app = await electron.launch({ args: [main], env: { ...process.env, DESK_E2E_FAKE_MEDIA: '' } });
  try {
    const page = await app.firstWindow();
    expect(await app.evaluate(({ app }) => app.commandLine.hasSwitch('use-fake-device-for-media-stream'))).toBe(false);
    await page.locator('#record').click();
    await expect(page.locator('#state')).toHaveText('Saved', { timeout: 15000 });
    const pcm = execFileSync('ffmpeg', ['-v', 'error', '-i', output, '-vn', '-ac', '1', '-ar', '8000', '-f', 's16le', '-']);
    // Resampling and skipped packets can shift the captured tone's phase.
    // Average whole-cycle 100 ms windows so valid audio cannot cancel itself
    // across the recording; keep the same signal and wrong-frequency limits.
    const windowBytes = 800 * 2;
    const windows = Math.floor(pcm.length / windowBytes);
    expect(windows).toBeGreaterThan(0);
    const magnitude = (hz: number) => {
      let sum = 0;
      for (let w = 0; w < windows; w++) {
        let real = 0, imag = 0;
        for (let n = 0; n < 800; n++) {
          const x = pcm.readInt16LE(w * windowBytes + n * 2) / 32768;
          real += x * Math.cos(2 * Math.PI * hz * n / 8000);
          imag += x * Math.sin(2 * Math.PI * hz * n / 8000);
        }
        sum += 2 * Math.hypot(real, imag) / 800;
      }
      return sum / windows;
    };
    // Chromium's mixer changes gain between runs. Keep the usable-signal
    // minimum, and require 20 dB rejection of the unrelated tone regardless
    // of output gain; an absolute noise ceiling incorrectly tests the mixer.
    const signal = magnitude(500);
    expect(signal).toBeGreaterThan(0.02);
    expect(magnitude(400) / signal).toBeLessThan(0.1);
  } finally { await closeApp(app); }
});
