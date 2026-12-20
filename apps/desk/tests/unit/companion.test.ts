import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Computer } from '../../../relay/src/computer';
import type { CfWebSocket, DurableObjectState } from '../../../relay/src/cf';
import { allowed } from '../../src/shared/companion/allow';
import {
  aesKey,
  b64u,
  deviceKeyBytes,
  ecdhKeys,
  newId,
  open,
  pairKey,
  parsePairHash,
  randomBytes,
  ReplayGuard,
  seal,
  type DeskMsg,
} from '../../src/shared/companion/protocol';
import { CompanionFiles, previewArgs } from '../../src/main/companion/files';
import { sseTypes } from '../../src/main/companion/engineEvents';
import { CompanionService, type WsLike } from '../../src/main/companion/service';
import { CompanionStore } from '../../src/main/companion/store';

describe('companion protocol', () => {
  it('seals and opens, and refuses a tampered message, the wrong direction or phone', async () => {
    const key = await aesKey(randomBytes(32));
    const cid = newId();
    const did = newId();
    const s = await seal(key, { op: 'hello' }, cid, did, 'p2d');
    expect((await open(key, s, cid, did, 'p2d')).op).toBe('hello');
    await expect(open(key, s, cid, did, 'd2p')).rejects.toThrow();
    await expect(open(key, s, cid, newId(), 'p2d')).rejects.toThrow();
    const bad = s.slice(0, -2) + (s.endsWith('A') ? 'BB' : 'AA');
    await expect(open(key, bad, cid, did, 'p2d')).rejects.toThrow();
  });

  it('both sides derive the same device key from the pairing', async () => {
    const P = randomBytes(32);
    const cid = newId();
    const did = newId();
    const a = await ecdhKeys();
    const b = await ecdhKeys();
    const ka = await deviceKeyBytes(a.privateKey, b.pub, P, cid, did);
    const kb = await deviceKeyBytes(b.privateKey, a.pub, P, cid, did);
    expect(b64u(ka)).toBe(b64u(kb));
    // another pairing secret (a different QR code) gives another key
    expect(b64u(await deviceKeyBytes(a.privateKey, b.pub, randomBytes(32), cid, did))).not.toBe(b64u(ka));
  });

  it('drops replays and stale messages', () => {
    const g = new ReplayGuard();
    const now = 1_000_000_000;
    expect(g.ok({ ts: now, n: 'a' }, now)).toBe(true);
    expect(g.ok({ ts: now, n: 'a' }, now)).toBe(false);
    expect(g.ok({ ts: now - 10 * 60_000, n: 'b' }, now)).toBe(false);
  });

  it('reads the pairing link', () => {
    const P = randomBytes(32);
    const cid = newId();
    const got = parsePairHash(`#${cid}.${b64u(P)}`);
    expect(got?.computerId).toBe(cid);
    expect(b64u(got!.pairSecret)).toBe(b64u(P));
    expect(parsePairHash('#nope')).toBeNull();
  });
});

describe('companion allow-list', () => {
  const item = 'abcdef012345';
  it('lets a phone read projects, the inbox and clips, and stop / resume / answer', () => {
    expect(allowed('GET', '/api/history')).toBe(true);
    expect(allowed('GET', `/api/history/item/${item}`)).toBe(true);
    expect(allowed('GET', `/api/history/item/${item}/progress?n=30`)).toBe(true);
    expect(allowed('POST', `/api/history/item/${item}/stop`)).toBe(true);
    expect(allowed('POST', `/api/history/item/${item}/resume`, {})).toBe(true);
    expect(allowed('GET', '/api/inbox')).toBe(true);
    expect(allowed('POST', '/api/inbox/answer', { keys: ['0123456789abcdef'] })).toBe(true);
    expect(allowed('POST', '/api/inbox/answer', { keys: ['0123456789abcdef'], answer: { approve: [], keep: ['1', '2'] } })).toBe(true);
    expect(allowed('GET', `/api/outputs/${item}`)).toBe(true);
  });

  it('refuses everything else', () => {
    expect(allowed('POST', '/api/delete/hard', { confirm: true })).toBe(false);
    expect(allowed('POST', `/api/outputs/${item}/clip/edit`, { ops: [] })).toBe(false);
    expect(allowed('GET', '/api/roots')).toBe(false);
    expect(allowed('GET', '/api/stream')).toBe(false);
    expect(allowed('POST', '/api/history/open', { dir: '/' })).toBe(false);
    expect(allowed('GET', `/api/history/item/${item}/../../roots`)).toBe(false);
    expect(allowed('POST', `/api/history/item/${item}/stop`, { x: 1 })).toBe(false);
    expect(allowed('POST', '/api/inbox/answer', { keys: ['0123456789abcdef'], answer: { pick: 1 } })).toBe(false);
    expect(allowed('POST', '/api/inbox/answer', { keys: ['0123456789abcdef', 'fedcba9876543210'] })).toBe(false);
    expect(allowed('GET', '/api/inbox', { a: 1 })).toBe(false);
  });
});

describe('companion helpers', () => {
  it('reads event types out of a server-sent event stream', () => {
    const got: string[] = [];
    const rest = sseTypes(': connected\n\nevent: status\ndata: {}\n\nevent: inbox\ndata: {"a":1}\n\nevent: run-', (t) => got.push(t));
    expect(got).toEqual(['status', 'inbox']);
    expect(rest).toBe('event: run-');
  });

  it('makes a 540p preview of at most 3 minutes, never upscaled', () => {
    const a = previewArgs('/in.mp4', '/out.mp4', 'libx264');
    expect(a).toContain('180');
    expect(a.join(' ')).toContain('min(540,ih)');
    expect(a.slice(-1)[0]).toBe('/out.mp4');
  });
});

// ------------------------------------------------------------------------------- end to end through the relay

class FakeState implements DurableObjectState {
  sockets: Sock[] = [];
  data = new Map<string, unknown>();
  storage = { get: async <T,>(k: string) => this.data.get(k) as T | undefined, put: async (k: string, v: unknown) => void this.data.set(k, v), setAlarm: async () => undefined };
  acceptWebSocket(ws: CfWebSocket, tags: string[] = []) {
    (ws as Sock).tags = tags;
    this.sockets.push(ws as Sock);
  }
  getWebSockets(tag?: string) {
    return this.sockets.filter((w) => !tag || w.tags.includes(tag));
  }
}

/** The relay side of one socket; `peer` gets what the relay sends. */
class Sock implements CfWebSocket {
  tags: string[] = [];
  att: unknown = null;
  constructor(
    private readonly st: FakeState,
    public peer: (d: string) => void,
    public onClose: (code: number) => void = () => undefined,
  ) {}
  send(d: string) {
    queueMicrotask(() => this.peer(d));
  }
  close(code = 1000) {
    this.st.sockets = this.st.sockets.filter((w) => w !== this);
    queueMicrotask(() => this.onClose(code));
  }
  serializeAttachment(v: unknown) {
    this.att = structuredClone(v);
  }
  deserializeAttachment() {
    return this.att;
  }
}

function relayHarness() {
  const st = new FakeState();
  const co = new Computer(st);
  /** the desktop's WebSocket class, wired straight into the relay object */
  class DeskWs implements WsLike {
    readyState = 0;
    onopen: WsLike['onopen'] = null;
    onclose: WsLike['onclose'] = null;
    onerror: WsLike['onerror'] = null;
    onmessage: WsLike['onmessage'] = null;
    sock: Sock;
    constructor(url: string) {
      const cid = url.split('/').pop()!;
      this.sock = new Sock(st, (d) => this.onmessage?.({ data: d }), (code) => this.onclose?.({ code }));
      co.connect(this.sock, 'desk', cid, '');
      queueMicrotask(() => {
        this.readyState = 1;
        this.onopen?.({});
      });
    }
    send(d: string) {
      if (d === 'ping') return;
      void co.webSocketMessage(this.sock, d);
    }
    close() {
      this.readyState = 3;
      this.sock.close();
      void co.webSocketClose(this.sock);
    }
  }
  function phone(cid: string, did: string) {
    const inbox: Record<string, unknown>[] = [];
    let closed: number | null = null;
    const sock = new Sock(st, (d) => inbox.push(JSON.parse(d)), (code) => (closed = code));
    co.connect(sock, 'phone', cid, did);
    return { inbox, send: (f: unknown) => co.webSocketMessage(sock, JSON.stringify(f)), closed: () => closed };
  }
  return { DeskWs, phone };
}

const tick = (ms = 20) => new Promise((r) => setTimeout(r, ms));
async function until<T>(f: () => T | undefined | null | false | Promise<T | undefined | null | false>, ms = 3000): Promise<T> {
  const end = Date.now() + ms;
  for (;;) {
    const v = await f();
    if (v) return v;
    if (Date.now() > end) throw new Error('timed out');
    await tick(10);
  }
}

describe('companion end to end (desktop <-> relay <-> phone)', () => {
  let dir: string;
  beforeEach(() => {
    dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rf-companion-'));
  });
  afterEach(() => fs.rmSync(dir, { recursive: true, force: true }));

  it('pairs from the QR link, answers allowed requests, refuses others, sends files, and drops a removed phone', async () => {
    const { DeskWs, phone } = relayHarness();
    const calls: string[] = [];
    const actions: string[] = [];
    const store = new CompanionStore(dir, null);
    const svc = new CompanionService({
      store,
      relayUrl: () => 'https://relay.test',
      engine: async (m, p) => {
        calls.push(`${m} ${p}`);
        return { status: 200, body: { items: [{ id: 'abcdef012345', name: 'Trip' }] } };
      },
      events: () => () => undefined,
      file: async (_i, clip, kind) => (clip === 'c1' ? { data: new Uint8Array(400_000).fill(7), mime: kind === 'cover' ? 'image/jpeg' : 'video/mp4' } : null),
      info: () => ({ name: 'Studio Mac', lang: 'en', accent: 'teal' }),
      onAction: (a) => actions.push(a.kind),
      WebSocket: DeskWs,
    });
    await svc.start();
    await until(() => svc.status().relay === 'online');
    const st = await svc.pair();
    const link = parsePairHash(new URL(st.pairing!.link).hash)!;
    const did = newId();

    // the phone pairs
    const p = phone(link.computerId, did);
    expect(await until(() => p.inbox[0])).toEqual({ t: 'desk', online: true });
    const pk = await pairKey(link.pairSecret, link.computerId);
    const mine = await ecdhKeys();
    await p.send({ k: 'pair', d: await seal(pk, { op: 'pair', pub: mine.pub, name: 'iPhone', v: 1 }, link.computerId, did, 'p2d') });
    const pairedFrame = await until(() => p.inbox.find((f) => f.k === 'pair') as { d: string } | undefined);
    const paired = await open<DeskMsg>(pk, pairedFrame.d, link.computerId, did, 'd2p');
    expect(paired.op).toBe('paired');
    const key = await aesKey(await deviceKeyBytes(mine.privateKey, (paired as { pub: string }).pub, link.pairSecret, link.computerId, did));
    expect(svc.status().phones.map((x) => x.name)).toEqual(['iPhone']);
    expect(svc.status().pairing).toBeNull(); // the code worked once

    const ask = async (m: object) => p.send({ k: 'dev', d: await seal(key, m, link.computerId, did, 'p2d') });
    const answers = async () => Promise.all(p.inbox.filter((f) => f.k === 'dev').map((f) => open<DeskMsg>(key, f.d as string, link.computerId, did, 'd2p')));

    // an allowed call reaches the engine; a forbidden one does not
    await ask({ op: 'req', id: 1, m: 'GET', p: '/api/history' });
    await ask({ op: 'req', id: 2, m: 'POST', p: '/api/delete/hard', b: { confirm: true } });
    await ask({ op: 'req', id: 3, m: 'POST', p: '/api/history/item/abcdef012345/stop' });
    await until(async () => (await answers()).filter((x) => x.op === 'res').length >= 3);
    await until(() => calls.length >= 2);
    const res = (await answers()).filter((x) => x.op === 'res') as { id: number; s: number }[];
    expect(res.find((r) => r.id === 1)?.s).toBe(200);
    expect(res.find((r) => r.id === 2)?.s).toBe(403);
    expect(calls).toEqual(['GET /api/history', 'POST /api/history/item/abcdef012345/stop']);
    expect(actions).toEqual(['paired', 'stop']);

    // a replayed message is ignored
    const replay = p.inbox.length;
    const again = await seal(key, { op: 'req', id: 9, m: 'GET', p: '/api/inbox' }, link.computerId, did, 'p2d');
    await p.send({ k: 'dev', d: again });
    await p.send({ k: 'dev', d: again });
    await tick(60);
    expect(calls.filter((c) => c === 'GET /api/inbox')).toHaveLength(1);
    expect(p.inbox.length).toBe(replay + 1);

    // a file comes in sealed chunks
    await ask({ op: 'file', id: 4, item: 'abcdef012345', clip: 'c1', kind: 'preview' });
    const chunks = await until(async () => {
      const c = (await answers()).filter((x) => x.op === 'chunk' && (x as { id: number }).id === 4) as { i: number; of: number; d: string }[];
      return c.length && c.length === c[0].of ? c : null;
    });
    expect(chunks[0].of).toBe(3);
    const total = chunks.reduce((n, c) => n + Buffer.from(c.d, 'base64url').length, 0);
    expect(total).toBe(400_000);

    // the key file never holds a readable copy of a key under safeStorage; here (no keychain) it is a 0600 file
    if (process.platform !== 'win32') expect(fs.statSync(path.join(dir, 'companion.json')).mode & 0o077).toBe(0);

    // removed on the desktop: the relay drops the phone, later messages are not answered
    svc.remove(did);
    await until(() => p.closed() === 4004);
    expect(svc.status().phones).toEqual([]);
    svc.stop();
  });

  it('ignores a pairing attempt with the wrong code, and an expired one', async () => {
    const { DeskWs, phone } = relayHarness();
    let now = Date.now();
    const svc = new CompanionService({
      store: new CompanionStore(dir, null),
      relayUrl: () => 'https://relay.test',
      engine: async () => ({ status: 200, body: {} }),
      events: () => () => undefined,
      file: async () => null,
      info: () => ({ name: 'Mac', lang: 'en', accent: 'teal' }),
      WebSocket: DeskWs,
      now: () => now,
    });
    await svc.start();
    await until(() => svc.status().relay === 'online');
    const link = parsePairHash(new URL((await svc.pair()).pairing!.link).hash)!;
    const did = newId();
    const p = phone(link.computerId, did);
    const wrong = await pairKey(randomBytes(32), link.computerId);
    const mine = await ecdhKeys();
    await p.send({ k: 'pair', d: await seal(wrong, { op: 'pair', pub: mine.pub, name: 'x', v: 1 }, link.computerId, did, 'p2d', now) });
    await tick(50);
    expect(svc.status().phones).toEqual([]);
    now += 6 * 60_000; // past the 5-minute code
    const right = await pairKey(link.pairSecret, link.computerId);
    await p.send({ k: 'pair', d: await seal(right, { op: 'pair', pub: mine.pub, name: 'x', v: 1 }, link.computerId, did, 'p2d', now) });
    await tick(50);
    expect(svc.status().phones).toEqual([]);
    expect(p.inbox.some((f) => f.k === 'pair')).toBe(false);
    svc.stop();
  });
});

it('serves only the requested current version to a paired phone', async () => {
  const clip = { id: 'one', edited_stale: false, files: [{ path: '/a.mp4', v: 1 }, { path: '/b.mp4', v: 2 }] };
  const files = new CompanionFiles({
    engine: async () => ({ status: 200, body: { clips: [clip] } }),
    cacheDir: '', ffmpeg: () => '', encoders: () => [],
  });
  const render = vi.spyOn(files, 'preview').mockRejectedValue(new Error('chosen'));
  const get = (path: string, v: number) => files.get('item', 'one', 'preview', JSON.stringify([path, v]));
  expect(await get('/b.mp4', 1)).toBeNull();
  expect(await get('../secret.mp4', 2)).toBeNull();
  clip.edited_stale = true;
  expect(await get('/b.mp4', 2)).toBeNull();
  expect(render).not.toHaveBeenCalled();
  clip.edited_stale = false;
  await expect(get('/b.mp4', 2)).rejects.toThrow('chosen');
  expect(render).toHaveBeenCalledWith('/b.mp4');
});

it('limits review writes to a version, timestamp and bounded note', () => {
  const call = (body:unknown) => allowed('POST', '/api/review/abcdef012345',body);
  expect(call({variant:'one',at:1})).toBe(true);
  expect(call({variant:'one',at:1,id:'note_0001',note:'trim here'})).toBe(true);
  expect(call({variant:'one',at:-1})).toBe(false);
  expect(call({variant:'one',at:1,extra:true})).toBe(false);
  expect(call({variant:'one',at:1,id:'note_0001',note:'a'.repeat(501)})).toBe(false);
});
