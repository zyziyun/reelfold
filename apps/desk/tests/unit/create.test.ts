// Create page: client paths + bodies, routes (round trip, flag off -> home), recorder IPC schemas, the media
// permission predicate, the CSP addition, money formatting, the teleprompter pace, and no hard-coded copy in create/.
import fs from 'node:fs';
import path from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import { CNY_CAPS, CNY_PER_USD, CreateClient, NO_CAP, reviewedSrt, snapCap, swatch, USD_CAPS_CNY, usdOf, yuan } from '../../src/shared/create';
import { EngineClient } from '../../src/shared/engineClient';
import { validateIpc } from '../../src/shared/ipc';
import { allowMedia, createFlagFrom, MAX_CHUNK } from '../../src/shared/recIpc';
import { buildCsp } from '../../src/main/security';
import { createHref, parseCreate, type CreateRoute } from '../../src/renderer/src/create/routes';
import { setCreatePrefs } from '../../src/renderer/src/create/flag';
import { href, parseRoute } from '../../src/renderer/src/lib/router';
import { lineSeconds } from '../../src/renderer/src/create/record/recModel';
import { pickMime } from '../../src/renderer/src/create/record/useRecorder';

function fakeFetch(reply: unknown = { ok: true }, status = 200) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const f = async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    return new Response(JSON.stringify(reply), { status });
  };
  return { f, calls };
}

describe('CreateClient', () => {
  it('maps calls to /api/create/* with the right bodies', async () => {
    const { f, calls } = fakeFetch();
    const c = new EngineClient('app://desk', 'tok', f).create;
    await c.formats();
    await c.plan({ prompt: 'series ad', budget_cny: 60, lang: 'zh' });
    await c.setSource('fp-e04', '07', 'cloud:veo/veo-3.1-fast');
    await c.estimate('fp-e04', 'finals', ['07', '11']);
    await c.run('fp-e04', { stage: 'finals', estimate_id: 'est-0123456789', confirm_code: 'deadbeef', max_cny: 68 });
    await c.handoff('fp-e04', ['zh', 'en'], false);
    await c.ingest('/Users/me/.config/vstudio/recordings/x', 'project:talkinghead');
    await c.setCap(300);
    expect(calls.map((x) => `${x.init?.method} ${x.url.replace('app://desk', '')}`)).toEqual([
      'GET /api/create/formats',
      'POST /api/create/plan',
      'POST /api/create/episodes/fp-e04/shots/07',
      'GET /api/create/episodes/fp-e04/estimate?stage=finals&only=07,11',
      'POST /api/create/episodes/fp-e04/run',
      'POST /api/create/episodes/fp-e04/handoff',
      'POST /api/create/record/ingest',
      'POST /api/create/spend/cap',
    ]);
    expect(JSON.parse(String(calls[4].init?.body))).toEqual({ stage: 'finals', estimate_id: 'est-0123456789', confirm_code: 'deadbeef', max_cny: 68 });
    expect((calls[0].init?.headers as Record<string, string>).Authorization).toBe('Bearer tok');
  });

  it('refuses bad ids, shots, sources and confirm codes before any request', () => {
    const { f, calls } = fakeFetch();
    const c = new CreateClient((m, p, b) => f(p, { method: m, body: JSON.stringify(b) }).then((r) => r.json()));
    expect(() => c.episode('../etc')).toThrow();
    expect(() => c.setSource('ep-e01', '7a', 'record')).toThrow();
    expect(() => c.setSource('ep-e01', '07', 'https://evil.example')).toThrow();
    expect(() => c.run('ep-e01', { stage: 'finals', confirm_code: 'XYZ' })).toThrow();
    expect(calls).toEqual([]);
  });

  it('formats money and source swatches', () => {
    expect(yuan(53)).toBe('¥53');
    expect(yuan(5)).toBe('¥5');
    expect(yuan(3.41)).toBe('¥3.4');
    expect(yuan(null)).toBe('¥–');
    expect(swatch('mcp', 'kling-mcp')).toBe('kling');
    expect(swatch('cloud', 'minimax')).toBe('hailuo');
    expect(swatch('manual', 'jimeng')).toBe('seed');
    expect(swatch('record')).toBe('record');
  });

  it('shows dollars at the engine’s own rate', () => {
    const rates = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../../../lib/vstudio/create/rates.json'), 'utf8'));
    expect(rates.currency).toBe('CNY');
    expect(rates.fx.USD).toBe(CNY_PER_USD);
    expect(usdOf(50 * CNY_PER_USD)).toBe('$50');
    expect(usdOf(300)).toBe('$42');
    expect(usdOf(10)).toBe('$1.41');
    expect(usdOf(null)).toBe('$–');
  });

  it('snaps a saved yuan cap down to a dollar choice (never "$42", never a higher limit)', () => {
    expect(snapCap(300, USD_CAPS_CNY)).toBe(106.5);
    expect(usdOf(snapCap(300, USD_CAPS_CNY))).toBe('$15');
    expect(usdOf(snapCap(500, USD_CAPS_CNY))).toBe('$50');
    expect(usdOf(snapCap(1000, USD_CAPS_CNY))).toBe('$100');
    expect(usdOf(snapCap(1065, USD_CAPS_CNY))).toBe('$150');
    expect(snapCap(710, USD_CAPS_CNY)).toBe(710);
    for (const v of [120, 300, 354.9, 500, 709, 1000, 5000]) expect(snapCap(v, USD_CAPS_CNY)!).toBeLessThanOrEqual(v);
    // below every choice: the lowest
    expect(usdOf(snapCap(100, USD_CAPS_CNY))).toBe('$15');
    expect(snapCap(355, CNY_CAPS)).toBe(300);
    expect(snapCap(NO_CAP, USD_CAPS_CNY)).toBe(NO_CAP);
    expect(snapCap(null, USD_CAPS_CNY)).toBeNull();
    expect(snapCap(0, USD_CAPS_CNY)).toBe(0);
  });
});

describe('Create routes', () => {
  afterEach(() => setCreatePrefs({ createPage: false }));

  it('round-trips every screen', () => {
    const rs: CreateRoute[] = [
      { screen: 'home' },
      { screen: 'series', sid: 'if-ads', tab: 'bible' },
      { screen: 'series', sid: 'if-ads', tab: 'making' },
      { screen: 'episode', eid: 'if-ads-e04', tab: 'storyboard' },
      { screen: 'episode', eid: 'if-ads-e04', tab: 'takes' },
      { screen: 'record' },
      { screen: 'record', eid: 'if-ads-e04', shot: '07' },
      { screen: 'record', sid: 'if-ads' },
      { screen: 'new' },
      { screen: 'new', format: 'sketch' },
    ];
    setCreatePrefs({ createPage: true, experimental: true }); // #/create/new is behind Settings › Advanced › Experimental
    for (const r of rs) {
      const h = createHref(r);
      const top = parseRoute(h);
      expect(top.name).toBe('create');
      expect(parseCreate(top.name === 'create' ? top.path : [])).toEqual(r);
      expect(href(top)).toBe(h);
    }
    // Settings › Video generation is a section of the settings sub-nav (settings/registry.ts)
    expect(parseRoute('#/settings/video')).toEqual({ name: 'settings', section: 'video' });
    expect(parseCreate(['e', 'BAD!'])).toEqual({ screen: 'home' });
    // the recorder is its own screen, never a format to plan
    expect(parseCreate(['new', 'record'])).toEqual({ screen: 'new' });
  });

  it('with the flag off every create hash lands on Home (and video settings on Settings)', () => {
    setCreatePrefs({ createPage: false });
    expect(parseRoute('#/create')).toEqual({ name: 'home' });
    expect(parseRoute('#/create/e/if-ads-e04/storyboard')).toEqual({ name: 'home' });
    expect(parseRoute('#/settings/video')).toEqual({ name: 'settings', section: 'video' }); // hidden: the shell shows General
    expect(parseRoute('#/inbox')).toEqual({ name: 'inbox' });
  });
});

describe('recorder IPC + permissions', () => {
  it('validates rec:* payloads (chunk size, tracks, session ids)', () => {
    const ok = { sessionId: '20261006-120000-side-hustle', track: 'camera', seq: 0, data: new Uint8Array([1, 2, 3]) };
    expect(validateIpc('rec:chunk', ok)).toMatchObject({ track: 'camera', seq: 0 });
    expect(() => validateIpc('rec:chunk', { ...ok, data: new Uint8Array(MAX_CHUNK + 1) })).toThrow();
    expect(() => validateIpc('rec:chunk', { ...ok, data: new Uint8Array(0) })).toThrow();
    expect(() => validateIpc('rec:chunk', { ...ok, track: 'speaker' })).toThrow();
    expect(() => validateIpc('rec:chunk', { ...ok, sessionId: '../../etc' })).toThrow();
    expect(() => validateIpc('rec:begin', { slug: 'Bad Slug', script: [], tracks: ['camera'] })).toThrow();
    expect(validateIpc('rec:begin', { slug: 'ep4', script: ['Line one.'], tracks: ['camera', 'mic'] })).toMatchObject({ slug: 'ep4' });
    expect(() => validateIpc('rec:mark', { sessionId: ok.sessionId, t: -1, kind: 'retake', line: 0 })).toThrow();
    expect(validateIpc('secrets:set', { name: 'kling', value: 'x'.repeat(1200) })).toMatchObject({ name: 'kling' });
    expect(() => validateIpc('secrets:set', { name: 'minimax', value: 'x'.repeat(401) })).toThrow();
  });

  it('allows camera / mic only from our window and origin with the flag on', () => {
    const base = { flag: true, fromMainWindow: true, isAppUrl: true, permission: 'media', mediaTypes: ['video', 'audio'] };
    expect(allowMedia(base)).toBe(true);
    expect(allowMedia({ ...base, flag: false })).toBe(false);
    expect(allowMedia({ ...base, fromMainWindow: false })).toBe(false);
    expect(allowMedia({ ...base, isAppUrl: false })).toBe(false);
    expect(allowMedia({ ...base, permission: 'geolocation' })).toBe(false);
    // getDisplayMedia asks for 'media' with no types (Electron 44): the screen she picked must get through
    expect(allowMedia({ ...base, mediaTypes: [] })).toBe(true);
    expect(allowMedia({ ...base, mediaTypes: [], flag: false })).toBe(false);
    expect(allowMedia({ ...base, mediaTypes: ['video', 'screen'] })).toBe(false);
    expect(createFlagFrom(undefined, undefined)).toBe(true);
    expect(createFlagFrom(false, undefined)).toBe(false);
    expect(createFlagFrom(true, '0')).toBe(false);
    expect(createFlagFrom(false, '1')).toBe(true);
  });

  it('adds blob: to media-src only with the Create page on', () => {
    expect(buildCsp({ dev: false })).toContain("media-src 'self' vsmedia:;");
    expect(buildCsp({ dev: false, create: true })).toContain("media-src 'self' vsmedia: blob:;");
  });

  it('picks a recording format and paces the prompter', () => {
    expect(pickMime(['video/webm;codecs=vp9', 'video/webm'], (x) => x === 'video/webm')).toBe('video/webm');
    expect(pickMime(['a'], () => false)).toBeUndefined();
    expect(lineSeconds('one two three four five six seven')).toBeCloseTo(3, 0);
    expect(lineSeconds('我的副业上个月赚了三百一十二块')).toBeGreaterThan(1.2);
  });
});

describe('no hard-coded copy in create/', () => {
  it('every user-facing string comes from the locale files', () => {
    const root = path.resolve(import.meta.dirname, '../../src/renderer/src/create');
    const offenders: string[] = [];
    const walk = (d: string) => {
      for (const f of fs.readdirSync(d)) {
        const p = path.join(d, f);
        if (fs.statSync(p).isDirectory()) walk(p);
        else if (f.endsWith('.tsx')) {
          const src = fs.readFileSync(p, 'utf8').replace(/\/\/.*$/gm, '').replace(/\/\*[\s\S]*?\*\//g, '');
          src.split('\n').forEach((line, i) => {
            if (/[一-鿿]/.test(line)) offenders.push(`${f}:${i + 1} CJK: ${line.trim()}`);
            const jsxText = line.match(/[^=]>\s*([A-Za-z][A-Za-z ,.'!?]{2,})\s*<\//);
            if (jsxText) offenders.push(`${f}:${i + 1} text: ${jsxText[1]}`);
            const attr = line.match(/\b(placeholder|title|aria-label)="([A-Za-z][^"]{2,})"/);
            if (attr) offenders.push(`${f}:${i + 1} ${attr[1]}: ${attr[2]}`);
          });
        }
      }
    };
    walk(root);
    expect(offenders).toEqual([]);
  });
});

describe('series subtitle review', () => {
  const track = [
    { time: '00:00:00,000 --> 00:00:01,010', text: 'Start here', check: true },
    { time: '00:00:01,010 --> 00:00:02,020', text: 'Merci.', check: false },
    { time: '00:00:02,020 --> 00:00:03,000', text: 'ReelFold', check: true },
  ];
  it('requires an explicit answer for every flagged cue', () => {
    expect(reviewedSrt([], {})).toBeNull();
    for (const value of ['', ' \n\t', '\u200b\ufeff', 'a\0b']) {
      expect(reviewedSrt(track, { 0: value, 2: 'ReelFold' })).toBeNull();
    }
    expect(reviewedSrt(track, { 0: 'Début' })).toBeNull();
  });
  it('keeps positions, multiline text, names and unaffected translations without mutating the snapshot', () => {
    const srt = reviewedSrt(track, { 0: 'Commencez\r\n \r\nici', 1: 'ignored', 2: track[2].text });
    expect(srt).toBe([
      '1', track[0].time, 'Commencez', 'ici', '',
      '2', track[1].time, 'Merci.', '',
      '3', track[2].time, 'ReelFold', '',
    ].join('\n'));
    expect(track[0].text).toBe('Start here');
  });
});
