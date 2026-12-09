// One Durable Object per computer: holds that computer's desktop socket and its phones' sockets (WebSocket
// Hibernation: an idle connection costs nothing) and passes sealed strings between them. It never sees a key or a
// plaintext; it only checks sizes, the desktop's proof of its id, and a daily byte budget.
import { computerIdOf, ID_RE, unb64u, type DeskFrame, type PhoneFrame } from '../../desk/src/shared/companion/protocol';
import type { CfWebSocket, DurableObjectState, Env } from './cf';

/** one frame from a socket (base64 of a 192 KiB chunk + sealing is ~260 KiB) */
export const MAX_FRAME = 512 * 1024;
/** sockets per computer from phones (3 phones, with reconnect overlap) */
export const MAX_PHONE_SOCKETS = 8;
/** bytes passed per computer per UTC day: keeps one busy computer inside the free tier for everyone */
export const DAILY_BYTES = 400 * 1024 * 1024;
/** a desktop socket that has not proved its id by then is closed */
export const HELLO_MS = 10_000;

type Att = { role: 'desk'; cid: string; ok: boolean; at: number } | { role: 'phone'; cid: string; device: string };

const send = (ws: CfWebSocket, v: unknown) => {
  try {
    ws.send(JSON.stringify(v));
  } catch {
    /* closed meanwhile */
  }
};

export class Computer {
  private usage: { day: string; bytes: number; saved: number } | null = null;

  constructor(
    private readonly state: DurableObjectState,
    _env?: Env,
  ) {
    // keep-alive pings are answered by the runtime without waking this object
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const Pair = (globalThis as any).WebSocketRequestResponsePair;
    if (Pair && state.setWebSocketAutoResponse) state.setWebSocketAutoResponse(new Pair('ping', 'pong'));
  }

  private att(ws: CfWebSocket): Att | null {
    return (ws.deserializeAttachment() as Att | null) ?? null;
  }

  private desk(): CfWebSocket | null {
    return this.state.getWebSockets('desk').find((w) => (this.att(w) as { ok?: boolean } | null)?.ok) ?? null;
  }

  private phones(device?: string): CfWebSocket[] {
    return this.state.getWebSockets(device ? `d:${device}` : 'phone');
  }

  /** Workers entry: the Worker already checked the path; here the socket pair is made and accepted. */
  async fetch(req: Request): Promise<Response> {
    if (req.headers.get('upgrade')?.toLowerCase() !== 'websocket') return new Response('expected a WebSocket', { status: 426 });
    const url = new URL(req.url);
    const cid = url.searchParams.get('cid') ?? '';
    const role = url.searchParams.get('role');
    const device = url.searchParams.get('device') ?? '';
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const pair = new (globalThis as any).WebSocketPair();
    const [client, server] = [pair[0], pair[1]] as [unknown, CfWebSocket];
    const err = this.connect(server, role, cid, device);
    if (err) return new Response(err, { status: 400 });
    return new Response(null, { status: 101, webSocket: client } as ResponseInit);
  }

  /** null = accepted; else why not */
  connect(ws: CfWebSocket, role: string | null, cid: string, device: string, now = Date.now()): string | null {
    if (!ID_RE.test(cid)) return 'bad computer id';
    if (role === 'desk') {
      this.state.acceptWebSocket(ws, ['desk']);
      ws.serializeAttachment({ role: 'desk', cid, ok: false, at: now } satisfies Att);
      void this.state.storage.setAlarm(now + HELLO_MS);
      return null;
    }
    if (role !== 'phone' || !ID_RE.test(device)) return 'bad phone id';
    if (this.phones().length >= MAX_PHONE_SOCKETS) return 'too many phones';
    this.state.acceptWebSocket(ws, ['phone', `d:${device}`]);
    ws.serializeAttachment({ role: 'phone', cid, device } satisfies Att);
    const d = this.desk();
    send(ws, { t: 'desk', online: !!d });
    if (d) send(d, { t: 'phone', device, online: true });
    return null;
  }

  /** a desktop that never said hello is closed (alarm) */
  async alarm(now = Date.now()) {
    for (const w of this.state.getWebSockets('desk')) {
      const a = this.att(w) as { ok: boolean; at: number } | null;
      if (a && !a.ok && now - a.at >= HELLO_MS - 50) w.close(4001, 'no hello');
    }
  }

  private async spend(bytes: number, now = Date.now()): Promise<boolean> {
    const day = new Date(now).toISOString().slice(0, 10);
    if (!this.usage || this.usage.day !== day) {
      const got = await this.state.storage.get<{ day: string; bytes: number }>('usage');
      this.usage = got && got.day === day ? { ...got, saved: got.bytes } : { day, bytes: 0, saved: 0 };
    }
    if (this.usage.bytes + bytes > DAILY_BYTES) return false;
    this.usage.bytes += bytes;
    if (this.usage.bytes - this.usage.saved > 4 * 1024 * 1024) {
      this.usage.saved = this.usage.bytes;
      await this.state.storage.put('usage', { day, bytes: this.usage.bytes });
    }
    return true;
  }

  async webSocketMessage(ws: CfWebSocket, msg: string | ArrayBuffer) {
    const a = this.att(ws);
    if (!a) return ws.close(4000, 'unknown socket');
    if (typeof msg !== 'string' || msg.length > MAX_FRAME) return send(ws, { t: 'error', code: 'too-big' });
    let f: Record<string, unknown>;
    try {
      f = JSON.parse(msg);
    } catch {
      return send(ws, { t: 'error', code: 'bad-frame' });
    }
    if (!f || typeof f !== 'object') return;
    if (a.role === 'desk') return this.fromDesk(ws, a, f as DeskFrame);
    return this.fromPhone(ws, a, f as PhoneFrame);
  }

  private async fromDesk(ws: CfWebSocket, a: Extract<Att, { role: 'desk' }>, f: DeskFrame) {
    if ('t' in f && f.t === 'hello') {
      let ok = false;
      try {
        ok = typeof f.secret === 'string' && f.secret.length === 43 && (await computerIdOf(unb64u(f.secret))) === a.cid;
      } catch {
        ok = false;
      }
      if (!ok) return ws.close(4003, 'wrong secret');
      // one desktop per computer: an older socket (a restart, a second copy of the app) gives way
      for (const w of this.state.getWebSockets('desk')) if (w !== ws) w.close(4009, 'replaced');
      ws.serializeAttachment({ ...a, ok: true });
      send(ws, { t: 'ready' });
      const seen = new Set<string>();
      for (const p of this.phones()) {
        send(p, { t: 'desk', online: true });
        const d = (this.att(p) as { device: string }).device;
        if (!seen.has(d)) send(ws, { t: 'phone', device: d, online: true });
        seen.add(d);
      }
      return;
    }
    if (!a.ok) return ws.close(4001, 'hello first');
    if ('t' in f && f.t === 'drop') {
      if (typeof f.device === 'string') for (const p of this.phones(f.device)) p.close(4004, 'removed');
      return;
    }
    if (!('to' in f) || typeof f.to !== 'string' || !ID_RE.test(f.to) || (f.k !== 'pair' && f.k !== 'dev') || typeof f.d !== 'string') return send(ws, { t: 'error', code: 'bad-frame' });
    if (!(await this.spend(f.d.length))) return send(ws, { t: 'error', code: 'daily-limit' });
    for (const p of this.phones(f.to)) send(p, { k: f.k, d: f.d });
  }

  private async fromPhone(ws: CfWebSocket, a: Extract<Att, { role: 'phone' }>, f: PhoneFrame) {
    if ((f.k !== 'pair' && f.k !== 'dev') || typeof f.d !== 'string') return send(ws, { t: 'error', code: 'bad-frame' });
    const d = this.desk();
    if (!d) return send(ws, { t: 'desk', online: false });
    if (!(await this.spend(f.d.length))) return send(ws, { t: 'error', code: 'daily-limit' });
    send(d, { from: a.device, k: f.k, d: f.d });
  }

  async webSocketClose(ws: CfWebSocket) {
    const a = this.att(ws);
    if (!a) return;
    if (a.role === 'desk') {
      if (a.ok && !this.desk()) for (const p of this.phones()) send(p, { t: 'desk', online: false });
      return;
    }
    const d = this.desk();
    if (d && this.phones(a.device).filter((w) => w !== ws).length === 0) send(d, { t: 'phone', device: a.device, online: false });
  }

  async webSocketError(ws: CfWebSocket) {
    return this.webSocketClose(ws);
  }
}
