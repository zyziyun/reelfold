import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { AssetManager } from '../../src/main/assets';
import { findBundledRuntime, prependPath, runtimeEnv } from '../../src/main/runtime';
import { groupsFor, safeRel, type AssetManifest } from '../../src/shared/assets';

const body = crypto.randomBytes(300_000);
const sha = crypto.createHash('sha256').update(body).digest('hex');
let server: http.Server;
let base = '';
let rangeRequests = 0;
const retries = new Map<string, number>();

beforeAll(async () => {
  server = http.createServer((req, res) => {
    if (req.url?.startsWith('/busy')) {
      const n = (retries.get(req.url) ?? 0) + 1;
      retries.set(req.url, n);
      if (req.url === '/busy-long' || n === 1) {
        return void res.writeHead(503, { 'retry-after': req.url === '/busy-long' ? '1200' : new Date(Date.now() + 1000).toUTCString() }).end();
      }
    }
    if (req.url?.startsWith('/limited')) {
      const n = (retries.get(req.url) ?? 0) + 1;
      retries.set(req.url, n);
      if (req.url !== '/limited-once' || n === 1) {
        return void res.writeHead(429, { 'retry-after': req.url === '/limited-cancel' ? '60' : '0' }).end();
      }
    }
    if (req.url === '/missing') return void res.writeHead(404).end();
    if (req.url === '/slow') {
      res.writeHead(200, { 'content-length': body.length });
      res.write(body.subarray(0, 1000));
      return void setTimeout(() => res.end(body.subarray(1000)), 150);
    }
    const m = /bytes=(\d+)-/.exec(req.headers.range ?? '');
    if (m) {
      rangeRequests++;
      const from = Number(m[1]);
      res.writeHead(206, { 'content-length': body.length - from });
      return void res.end(body.subarray(from));
    }
    res.writeHead(200, { 'content-length': body.length });
    res.end(body);
  });
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});
afterAll(() => server.close());

function manifest(over: Partial<AssetManifest['groups'][0]> = {}): AssetManifest {
  return {
    groups: [
      { id: 'core', required: true, root: 'vstudio-cache', licence: 'test', files: [{ url: `${base}/f`, dest: 'models/a.bin', sha256: sha, size: body.length }], ...over },
      { id: 'asr-x', required: true, targets: ['other-arch'], root: 'm', licence: 't', files: [] },
    ],
  };
}

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'vsdesk-assets-'));

describe('AssetManager', () => {
  it('filters groups by target and reports missing required ones', () => {
    expect(groupsFor(manifest(), 'x').map((g) => g.id)).toEqual(['core']);
    const m = new AssetManager({ manifest: manifest(), dir: tmp(), target: 'x' });
    expect(m.missingRequired()).toEqual(['core']);
    expect(m.status().groups[0]).toMatchObject({ id: 'core', installed: false, bytes: body.length });
  });

  it('downloads, verifies and installs; env paths resolve; resume uses Range', async () => {
    const dir = tmp();
    const events: number[] = [];
    const m = new AssetManager({
      manifest: manifest({ env: { SOME_DIR: '', SOME_FILE: 'models/a.bin' } }),
      dir,
      target: 'x',
      onChange: (s) => events.push(s.groups.length),
    });
    // a partial file from an interrupted run
    const staging = path.join(dir, '.downloads', 'core');
    fs.mkdirSync(staging, { recursive: true });
    fs.writeFileSync(path.join(staging, `${sha}.part`), body.subarray(0, 1000));
    const st = await m.install();
    expect(st.groups[0].installed).toBe(true);
    expect(rangeRequests).toBe(1);
    expect(fs.readFileSync(path.join(dir, 'vstudio-cache', 'models', 'a.bin')).equals(body)).toBe(true);
    expect(m.env()).toEqual({ SOME_DIR: path.join(dir, 'vstudio-cache'), SOME_FILE: path.join(dir, 'vstudio-cache', 'models', 'a.bin') });
    expect(st.restartNeeded).toBe(true);
    m.markEngineStarted();
    expect(m.status().restartNeeded).toBe(false);
    expect(events.length).toBeGreaterThan(0);
  });

  it('rejects a checksum mismatch and leaves nothing installed', async () => {
    const dir = tmp();
    const bad = manifest();
    bad.groups[0].files[0].sha256 = '0'.repeat(64);
    const m = new AssetManager({ manifest: bad, dir, target: 'x' });
    const st = await m.install();
    expect(st.groups[0].installed).toBe(false);
    expect(st.groups[0].error).toMatch(/checksum mismatch/);
    expect(fs.existsSync(path.join(dir, 'vstudio-cache'))).toBe(false);
  });

  it('reports HTTP errors per group', async () => {
    const m = new AssetManager({ manifest: manifest({ files: [{ url: `${base}/missing`, dest: 'a', sha256: sha, size: 1 }] }), dir: tmp(), target: 'x' });
    expect((await m.install()).groups[0].error).toMatch(/HTTP 404/);
  });

  it('waits and resumes the same verified file after a rate limit', async () => {
    const dir = tmp();
    const staging = path.join(dir, '.downloads', 'core');
    fs.mkdirSync(staging, { recursive: true });
    fs.writeFileSync(path.join(staging, `${sha}.part`), body.subarray(0, 1000));
    const m = new AssetManager({ manifest: manifest({ files: [{ url: `${base}/limited-once`, dest: 'a', sha256: sha, size: body.length }] }), dir, target: 'x' });
    const started = Date.now();
    expect((await m.install()).groups[0].installed).toBe(true);
    expect(Date.now() - started).toBeGreaterThanOrEqual(950);
    expect(retries.get('/limited-once')).toBe(2);
    expect(fs.readFileSync(path.join(dir, 'vstudio-cache', 'a')).equals(body)).toBe(true);
  });

  it('bounds rate-limit retries and leaves the group available for manual retry', async () => {
    const m = new AssetManager({ manifest: manifest({ files: [{ url: `${base}/limited-always`, dest: 'a', sha256: sha, size: body.length }] }), dir: tmp(), target: 'x' });
    const st = await m.install();
    expect(st.groups[0].error).toMatch(/HTTP 429/);
    expect(st.groups[0].installed).toBe(false);
    expect(retries.get('/limited-always')).toBe(4);
    expect(m.busy).toBe(false);
  });

  it('cancels a server-requested retry wait immediately', async () => {
    let paused!: () => void;
    const waiting = new Promise<void>((r) => { paused = r; });
    const m = new AssetManager({ manifest: manifest({ files: [{ url: `${base}/limited-cancel`, dest: 'a', sha256: sha, size: body.length }] }), dir: tmp(), target: 'x', log: (s) => { if (s.includes('retry 1/3')) paused(); } });
    const install = m.install();
    await waiting;
    m.cancel();
    await install;
    expect(retries.get('/limited-cancel')).toBe(1);
    expect(m.busy).toBe(false);
    expect(m.status().groups[0].installed).toBe(false);
  });

  it('accepts an HTTP-date retry time for a temporarily unavailable source', async () => {
    const m = new AssetManager({ manifest: manifest({ files: [{ url: `${base}/busy-once`, dest: 'a', sha256: sha, size: body.length }] }), dir: tmp(), target: 'x' });
    const started = Date.now();
    expect((await m.install()).groups[0].installed).toBe(true);
    expect(Date.now() - started).toBeGreaterThanOrEqual(950);
    expect(retries.get('/busy-once')).toBe(2);
  });

  it('reports long server cooldowns without retrying earlier than requested', async () => {
    const m = new AssetManager({ manifest: manifest({ files: [{ url: `${base}/busy-long`, dest: 'a', sha256: sha, size: body.length }] }), dir: tmp(), target: 'x' });
    expect((await m.install()).groups[0].error).toMatch(/HTTP 503/);
    expect(retries.get('/busy-long')).toBe(1);
    expect(m.busy).toBe(false);
  });

  it('queues groups in the background: install never throws while busy, cancel(id) drops one, onIdle once', async () => {
    const g = (id: string) => ({ id, required: false, root: id, licence: 't', files: [{ url: `${base}/slow`, dest: 'a.bin', sha256: sha, size: body.length }] });
    let idle = 0;
    const m = new AssetManager({ manifest: { groups: [g('a'), g('b'), g('c')] }, dir: tmp(), target: 'x', onIdle: () => idle++ });
    const first = m.install(['a']);
    const second = m.install(['b', 'c']); // a is running: queued, not refused
    expect(m.busy).toBe(true);
    const st = m.status();
    expect(st.groups.find((x) => x.id === 'b')?.queued).toBe(true);
    m.cancel('c');
    expect(m.status().groups.find((x) => x.id === 'c')?.queued).toBeUndefined();
    await Promise.all([first, second]);
    const done = m.status();
    expect(done.groups.map((x) => [x.id, x.installed])).toEqual([['a', true], ['b', true], ['c', false]]);
    expect(done.busy).toBe(false);
    expect(idle).toBe(1);
  });

  it('a write error fails the group instead of throwing in the main process', async () => {
    const dir = tmp();
    const m = new AssetManager({ manifest: manifest(), dir, target: 'x' });
    fs.mkdirSync(path.join(dir, '.downloads', 'core', `${sha}.part`), { recursive: true }); // EISDIR on open
    const st = await m.install();
    expect(st.groups[0].installed).toBe(false);
    expect(st.groups[0].error).toBeTruthy();
    expect(m.busy).toBe(false);
  });

  it('reuses files already in the Hugging Face cache (content-addressed blobs): no download, no copy', async () => {
    const hub = tmp();
    const snap = path.join(hub, 'models--org--whisper', 'snapshots', 'rev1');
    fs.mkdirSync(snap, { recursive: true });
    fs.mkdirSync(path.join(hub, 'models--org--whisper', 'blobs'));
    fs.writeFileSync(path.join(hub, 'models--org--whisper', 'blobs', sha), body);
    fs.symlinkSync(path.join('..', '..', 'blobs', sha), path.join(snap, 'w.bin'));
    const grp = { id: 'asr', required: true, root: 'models/asr', env: { WHISPER: '' }, licence: 't', files: [{ url: 'https://huggingface.co/org/whisper/resolve/rev1/w.bin', dest: 'w.bin', sha256: sha, size: body.length }] };
    const noNet = (() => Promise.reject(new Error('network used'))) as unknown as typeof fetch;
    const dir = tmp();
    const m = new AssetManager({ manifest: { groups: [grp] }, dir, target: 'x', hfHub: hub, fetchImpl: noNet });
    expect(m.installed(m['groups'][0])).toBe(false);
    await m.scan();
    expect(m.status().groups[0].installed).toBe(true);
    expect(m.env()).toEqual({ WHISPER: snap });
    expect(fs.existsSync(path.join(dir, 'models', 'asr'))).toBe(false); // nothing copied
    // a restart reads installed.json: still installed, still no network
    const again = new AssetManager({ manifest: { groups: [grp] }, dir, target: 'x', hfHub: hub, fetchImpl: noNet });
    expect(again.status().groups[0].installed).toBe(true);
    expect((await again.install(['asr'])).groups[0].error).toBeUndefined();
  });

  it('discovers the optional Chinese voice after launch, with no download or engine restart', async () => {
    const dir = tmp();
    const grp = { id: 'tts-qwen-zh', required: false, root: 'voice', env: { VSTUDIO_QWEN_TTS_MODEL: '' }, licence: 't', files: [{ url: 'https://example.test/voice', dest: 'w.bin', sha256: sha, size: body.length }] };
    fs.mkdirSync(path.join(dir, 'voice'));
    fs.writeFileSync(path.join(dir, 'voice', 'w.bin'), body);
    const m = new AssetManager({ manifest: { groups: [grp] }, dir, target: 'x', hfHub: null });
    await m.scanForLaunch();
    m.markEngineStarted();
    expect(m.voiceRoot()).toBeUndefined();
    await m.scan();
    expect(m.voiceRoot()).toBe(path.join(dir, 'voice'));
    expect(m.status().restartNeeded).toBe(false);
    const again = new AssetManager({ manifest: { groups: [grp] }, dir, target: 'x', hfHub: null });
    expect(again.voiceRoot()).toBe(m.voiceRoot());
    const bad = new AssetManager({ manifest: { groups: [{ ...grp, files: [{ ...grp.files[0], sha256: 'f'.repeat(64) }] }] }, dir, target: 'x', hfHub: null });
    await bad.scan();
    expect(bad.voiceRoot()).toBeUndefined();
  });

  it('a shared root (engine cache) keeps its files, gets only the missing ones, and survives a restart', async () => {
    const shared = tmp();
    const other = crypto.randomBytes(1000);
    const osha = crypto.createHash('sha256').update(other).digest('hex');
    fs.mkdirSync(path.join(shared, 'fonts'), { recursive: true });
    fs.mkdirSync(path.join(shared, 'tts'), { recursive: true });
    fs.writeFileSync(path.join(shared, 'fonts', 'have.otf'), other); // installed earlier by the CLI
    fs.writeFileSync(path.join(shared, 'tts', 'keep.wav'), 'x'); // unrelated engine cache content
    const grp = {
      id: 'core', required: true, root: 'vstudio-cache', licence: 't',
      files: [
        { url: `${base}/nope`, dest: 'fonts/have.otf', sha256: osha, size: other.length },
        { url: `${base}/f`, dest: 'models/a.bin', sha256: sha, size: body.length },
      ],
    };
    const urls: string[] = [];
    const counting = ((u: string, init: RequestInit) => (urls.push(u), fetch(u, init))) as unknown as typeof fetch;
    const dir = tmp();
    const m = new AssetManager({ manifest: { groups: [grp] }, dir, target: 'x', roots: { core: shared }, hfHub: null, fetchImpl: counting });
    const st = await m.install();
    expect(st.groups[0].installed).toBe(true);
    expect(urls).toEqual([`${base}/f`]);
    expect(fs.readFileSync(path.join(shared, 'tts', 'keep.wav'), 'utf8')).toBe('x');
    expect(fs.readFileSync(path.join(shared, 'models', 'a.bin')).equals(body)).toBe(true);
    const again = new AssetManager({ manifest: { groups: [grp] }, dir, target: 'x', roots: { core: shared }, hfHub: null, fetchImpl: counting });
    expect(again.status().groups[0].installed).toBe(true);
    await again.install(['core']);
    expect(urls.length).toBe(1);
  });

  it('an older installed version is an upgrade: the new one installs, the old folder goes only on prune()', async () => {
    const dir = tmp();
    const old = path.join(dir, 'tool', 'v1');
    fs.mkdirSync(path.join(old, 'Chromium.app'), { recursive: true });
    fs.writeFileSync(path.join(old, 'Chromium.app', 'bin'), 'x');
    const at = new Date().toISOString();
    fs.writeFileSync(path.join(dir, 'installed.json'), JSON.stringify({
      tool: { root: old, sha256: ['0'.repeat(64)], at },
      // same pins, files gone: not installed, but not an upgrade either
      gone: { root: path.join(dir, 'gone'), sha256: [sha], at },
    }));
    const file = { url: `${base}/f`, dest: 'tool.bin', sha256: sha, size: body.length };
    const m = new AssetManager({
      manifest: { groups: [
        { id: 'tool', required: false, root: 'tool/v2', licence: 't', env: { TOOL: 'tool.bin' }, files: [file] },
        { id: 'gone', required: false, root: 'gone', licence: 't', files: [file] },
      ] },
      dir,
      target: 'x',
    });
    expect(m.env()).toEqual({}); // the old version is not used any more
    expect(m.upgrades()).toEqual(['tool']);
    await m.install(m.upgrades());
    expect(m.env()).toEqual({ TOOL: path.join(dir, 'tool', 'v2', 'tool.bin') });
    expect(m.upgrades()).toEqual([]);
    expect(fs.existsSync(old)).toBe(true); // an engine may still be rendering with it
    m.prune();
    expect(fs.existsSync(old)).toBe(false);
    expect(fs.existsSync(path.join(dir, 'tool', 'v2', 'tool.bin'))).toBe(true);
    expect(fs.existsSync(path.join(dir, 'stale.json'))).toBe(false);
    m.prune(); // nothing left to do
  });

  it('prune never leaves the asset dir and keeps folders an installed group uses', () => {
    const dir = tmp();
    const outside = tmp();
    fs.mkdirSync(path.join(dir, 'keep'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'installed.json'), JSON.stringify({ k: { root: path.join(dir, 'keep'), sha256: [], at: '' } }));
    fs.writeFileSync(path.join(dir, 'stale.json'), JSON.stringify([outside, path.join(dir, 'keep'), dir]));
    new AssetManager({ manifest: { groups: [] }, dir, target: 'x' }).prune();
    expect(fs.existsSync(outside)).toBe(true);
    expect(fs.existsSync(path.join(dir, 'keep'))).toBe(true);
    expect(fs.existsSync(dir)).toBe(true);
  });

  it('refuses paths that escape the root', () => {
    expect(() => safeRel('../x')).toThrow();
    expect(() => safeRel('a/../../x')).toThrow();
    expect(() => safeRel('C:\\x')).toThrow();
    expect(safeRel('./a/b')).toBe('a/b');
  });
});

describe('bundled runtime', () => {
  it('is found only when packaged or DESK_RUNTIME_DIR is set, and only if complete', () => {
    const root = tmp();
    expect(findBundledRuntime(root, false, {})).toBeNull();
    fs.mkdirSync(path.join(root, 'runtime', 'python', 'bin'), { recursive: true });
    fs.mkdirSync(path.join(root, 'runtime', 'vstudio', 'lib', 'vstudio'), { recursive: true });
    fs.writeFileSync(path.join(root, 'runtime', 'python', 'bin', 'python3'), '');
    expect(findBundledRuntime(root, true, {})).toBeNull(); // no runtime.json
    fs.writeFileSync(
      path.join(root, 'runtime', 'runtime.json'),
      JSON.stringify({ target: 'darwin-arm64', python: '3.12', vstudioCommit: 'abc', ffmpeg: 'x', h264Encoder: 'h264_videotoolbox', asr: 'mlx', builtAt: '' }),
    );
    const rt = findBundledRuntime(root, true, {})!;
    expect(rt.python).toBe(path.join(root, 'runtime', 'python', 'bin', 'python3'));
    expect(findBundledRuntime('/nowhere', false, { DESK_RUNTIME_DIR: path.join(root, 'runtime') })?.root).toBe(path.join(root, 'runtime'));
    const e = runtimeEnv(rt, {});
    expect(e.env).toMatchObject({
      VSTUDIO_H264_ENCODER: 'h264_videotoolbox',
      VSTUDIO_FFMPEG: path.join(rt.ffmpegBin, 'ffmpeg'),
      VSTUDIO_FFPROBE: path.join(rt.ffmpegBin, 'ffprobe'),
      PYTHONNOUSERSITE: '1',
      PYTHONDONTWRITEBYTECODE: '1',
      VSTUDIO_TTS_MODELS_MANAGED: '1', // the free voice's model comes from the app's downloads, never the engine's
    });
    expect(e).not.toHaveProperty('pythonPath'); // the engine owns the encoder now: no sitecustomize shim
    expect(runtimeEnv(rt, { DESK_H264_ENCODER: 'libx264' }).env.VSTUDIO_H264_ENCODER).toBe('libx264');
    expect(runtimeEnv(rt, { VSTUDIO_H264_ENCODER: 'h264_mf', DESK_H264_ENCODER: 'libx264' }).env.VSTUDIO_H264_ENCODER).toBe('h264_mf');
    const win = { ...rt, manifest: { ...rt.manifest, target: 'win32-x64' } };
    expect(runtimeEnv(win, {}).env.VSTUDIO_FFMPEG).toBe(path.join(rt.ffmpegBin, 'ffmpeg.exe'));
    expect(e.path).toEqual([path.dirname(rt.python), rt.ffmpegBin]); // scripts' `python3` is the bundled one
  });

  it('prependPath keeps a single PATH key whatever its case', () => {
    const out = prependPath({ Path: 'b', X: '1' }, ['a']);
    expect(Object.keys(out).filter((k) => k.toUpperCase() === 'PATH')).toEqual(['Path']);
    expect(out.Path).toBe(['a', 'b'].join(path.delimiter));
  });
});
