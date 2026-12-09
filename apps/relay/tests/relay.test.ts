import { beforeEach, describe, expect, it } from 'vitest';
import { b64u, computerIdOf, newId, randomBytes } from '../../desk/src/shared/companion/protocol';
import type { CfWebSocket, DurableObjectState } from '../src/cf';
import { Computer, DAILY_BYTES, HELLO_MS, MAX_FRAME, MAX_PHONE_SOCKETS } from '../src/computer';
import { handle } from '../src/index';

class FakeWs implements CfWebSocket {
  sent: unknown[] = [];
  closed: [number?, string?] | null = null;
  tags: string[] = [];
  private a: unknown = null;
  constructor(private readonly st: FakeState) {}
  send(d: string) {
    if (this.closed) throw new Error('closed');
    this.sent.push(JSON.parse(d));
  }
  close(code?: number, reason?: string) {
    this.closed = [code, reason];
    this.st.sockets = this.st.sockets.filter((w) => w !== this);
  }
  serializeAttachment(v: unknown) {
    this.a = structuredClone(v);
  }
  deserializeAttachment() {
    return this.a;
  }
  last() {
    return this.sent[this.sent.length - 1];
  }
}

class FakeState implements DurableObjectState {
  sockets: FakeWs[] = [];
  data = new Map<string, unknown>();
  alarmAt: number | null = null;
  storage = {
    get: async <T,>(k: string) => this.data.get(k) as T | undefined,
    put: async (k: string, v: unknown) => void this.data.set(k, v),
    setAlarm: async (at: number) => void (this.alarmAt = at),
  };
  acceptWebSocket(ws: CfWebSocket, tags: string[] = []) {
    (ws as FakeWs).tags = tags;
    this.sockets.push(ws as FakeWs);
  }
  getWebSockets(tag?: string) {
    return this.sockets.filter((w) => !tag || w.tags.includes(tag));
  }
}

let st: FakeState;
let co: Computer;
let secret: Uint8Array;
let cid: string;

async function deskUp() {
  const ws = new FakeWs(st);
  expect(co.connect(ws, 'desk', cid, '')).toBeNull();
  await co.webSocketMessage(ws, JSON.stringify({ t: 'hello', secret: b64u(secret), v: 1 }));
  return ws;
}

function phone(device = newId()) {
  const ws = new FakeWs(st);
  expect(co.connect(ws, 'phone', cid, device)).toBeNull();
  return { ws, device };
}

beforeEach(async () => {
  st = new FakeState();
  co = new Computer(st);
  secret = randomBytes(32);
  cid = await computerIdOf(secret);
});

describe('relay Durable Object', () => {
  it('accepts a desktop only with the secret behind its id', async () => {
    const bad = new FakeWs(st);
    co.connect(bad, 'desk', cid, '');
    await co.webSocketMessage(bad, JSON.stringify({ t: 'hello', secret: b64u(randomBytes(32)), v: 1 }));
    expect(bad.closed?.[0]).toBe(4003);
    const ws = await deskUp();
    expect(ws.last()).toEqual({ t: 'ready' });
    expect(ws.closed).toBeNull();
  });

  it('refuses frames from a desktop before hello and closes it when the hello never comes', async () => {
    const ws = new FakeWs(st);
    co.connect(ws, 'desk', cid, '');
    expect(st.alarmAt).not.toBeNull();
    await co.alarm(Date.now() + HELLO_MS);
    expect(ws.closed?.[0]).toBe(4001);
  });

  it('passes sealed strings both ways, only to the addressed phone', async () => {
    const desk = await deskUp();
    const a = phone();
    const b = phone();
    expect(a.ws.sent[0]).toEqual({ t: 'desk', online: true });
    expect(desk.sent).toContainEqual({ t: 'phone', device: a.device, online: true });
    await co.webSocketMessage(a.ws, JSON.stringify({ k: 'dev', d: 'abc' }));
    expect(desk.last()).toEqual({ from: a.device, k: 'dev', d: 'abc' });
    await co.webSocketMessage(desk, JSON.stringify({ to: b.device, k: 'dev', d: 'xyz' }));
    expect(b.ws.last()).toEqual({ k: 'dev', d: 'xyz' });
    expect(a.ws.sent).not.toContainEqual({ k: 'dev', d: 'xyz' });
  });

  it('tells a phone when the desktop is offline, and phones when it goes', async () => {
    const a = phone();
    expect(a.ws.sent[0]).toEqual({ t: 'desk', online: false });
    await co.webSocketMessage(a.ws, JSON.stringify({ k: 'pair', d: 'x' }));
    expect(a.ws.last()).toEqual({ t: 'desk', online: false });
    const desk = await deskUp();
    expect(a.ws.last()).toEqual({ t: 'desk', online: true });
    desk.close();
    await co.webSocketClose(desk);
    expect(a.ws.last()).toEqual({ t: 'desk', online: false });
  });

  it('a new desktop replaces the old one', async () => {
    const one = await deskUp();
    await deskUp();
    expect(one.closed?.[0]).toBe(4009);
  });

  it('caps phones, frame size and the daily bytes', async () => {
    const desk = await deskUp();
    for (let i = 0; i < MAX_PHONE_SOCKETS; i++) phone();
    expect(co.connect(new FakeWs(st), 'phone', cid, newId())).toBe('too many phones');
    const p = st.getWebSockets('phone')[0];
    await co.webSocketMessage(p, 'x'.repeat(MAX_FRAME + 1));
    expect(p.last()).toEqual({ t: 'error', code: 'too-big' });
    st.data.set('usage', { day: new Date().toISOString().slice(0, 10), bytes: DAILY_BYTES - 2 });
    await co.webSocketMessage(desk, JSON.stringify({ to: newId(), k: 'dev', d: 'abcd' }));
    expect(desk.last()).toEqual({ t: 'error', code: 'daily-limit' });
  });

  it('drops a removed phone at the desktop\'s word', async () => {
    const desk = await deskUp();
    const a = phone();
    await co.webSocketMessage(desk, JSON.stringify({ t: 'drop', device: a.device }));
    expect(a.ws.closed?.[0]).toBe(4004);
  });

  it('rejects bad ids', () => {
    expect(co.connect(new FakeWs(st), 'desk', 'short', '')).toBe('bad computer id');
    expect(co.connect(new FakeWs(st), 'phone', cid, '../x')).toBe('bad phone id');
  });
});

describe('Worker routing', () => {
  const env = {
    COMPUTER: {
      idFromName: (n: string) => ({ toString: () => n }),
      get: () => ({ fetch: async (r: Request) => new Response(new URL(r.url).search, { status: 200 }) }),
    },
    ASSETS: { fetch: async () => new Response('app') },
  };
  const ws = { upgrade: 'websocket' };

  it('routes desk and phone sockets to the computer object', async () => {
    const id = newId();
    const d = newId();
    expect(await (await handle(new Request(`https://r/v1/desk/${id}`, { headers: ws }), env)).text()).toBe(`?cid=${id}&role=desk`);
    expect(await (await handle(new Request(`https://r/v1/phone/${id}/${d}`, { headers: ws }), env)).text()).toBe(`?cid=${id}&role=phone&device=${d}`);
  });

  it('refuses bad paths and plain requests, serves the app elsewhere', async () => {
    expect((await handle(new Request('https://r/v1/desk/nope', { headers: ws }), env)).status).toBe(404);
    expect((await handle(new Request(`https://r/v1/desk/${newId()}`), env)).status).toBe(426);
    expect(await (await handle(new Request('https://r/v1/health'), env)).text()).toBe('ok');
    expect(await (await handle(new Request('https://r/'), env)).text()).toBe('app');
  });
});
