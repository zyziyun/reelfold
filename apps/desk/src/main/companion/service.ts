// Phone companion, desktop side: keeps one outbound WebSocket to the relay while Settings › Phone is on, pairs a phone
// from the QR code, and answers a paired phone's sealed requests - only those on the allow-list (shared/companion/
// allow.ts), forwarded to the engine like the desk's own. Nothing listens on a port: the Mac App Store build needs no
// network.server entitlement for this.
import { allowed, PHONE_EVENTS } from '../../shared/companion/allow';
import {
  aesKey,
  b64u,
  CHUNK_BYTES,
  computerIdOf,
  deviceKeyBytes,
  ecdhKeys,
  ID_RE,
  open,
  PAIR_TTL_MS,
  pairKey,
  pairLink,
  PROTOCOL,
  randomBytes,
  ReplayGuard,
  seal,
  type DeskMsg,
  type PhoneMsg,
  type RelayToDesk,
} from '../../shared/companion/protocol';
import type { CompanionStatus } from '../../shared/companion/types';
import type { CompanionStore } from './store';

export type { CompanionStatus };

export const DEFAULT_RELAY = 'https://remote.reelfold.com';


/** what the phone asked for, in words for a desktop notification ("From your phone: …") */
export type PhoneAction = { kind: 'stop' | 'resume' | 'answer' | 'undo' | 'paired'; item?: string; phone: string };

export interface WsLike {
  readyState: number;
  send(d: string): void;
  close(code?: number): void;
  onopen: ((e: unknown) => void) | null;
  onclose: ((e: { code?: number; reason?: string }) => void) | null;
  onerror: ((e: unknown) => void) | null;
  onmessage: ((e: { data: unknown }) => void) | null;
}

export interface CompanionDeps {
  store: CompanionStore;
  relayUrl: () => string;
  /** an engine call (the allow-list is checked before this) -> status + parsed JSON body */
  engine: (method: 'GET' | 'POST', path: string, body?: unknown) => Promise<{ status: number; body: unknown }>;
  /** engine stream events (type only); returns stop */
  events: (on: (type: string) => void) => () => void;
  /** a clip's cover image / small preview video, only files the engine lists for that clip */
  file: (item: string, clip: string, kind: 'cover' | 'preview', variant?: string) => Promise<{ data: Uint8Array; mime: string } | null>;
  info: () => { name: string; lang: string; accent: string };
  onStatus?: (s: CompanionStatus) => void;
  onAction?: (a: PhoneAction) => void;
  log?: (s: string) => void;
  WebSocket?: new (url: string) => WsLike;
  now?: () => number;
}

const OPEN = 1;

export class CompanionService {
  private ws: WsLike | null = null;
  private on = false;
  private relay: CompanionStatus['relay'] = 'off';
  private error: string | null = null;
  private cid = '';
  private retry = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private ping: ReturnType<typeof setInterval> | null = null;
  private pairing: { secret: Uint8Array<ArrayBuffer>; key: CryptoKey; expires: number } | null = null;
  private keys = new Map<string, CryptoKey>();
  private guards = new Map<string, ReplayGuard>();
  private online = new Set<string>();
  private stopEvents: (() => void) | null = null;
  private queue = new Map<string, Promise<void>>();

  constructor(private readonly d: CompanionDeps) {}

  private now() {
    return this.d.now?.() ?? Date.now();
  }

  status(): CompanionStatus {
    const p = this.pairing && this.pairing.expires > this.now() ? this.pairing : null;
    return {
      on: this.on,
      available: true,
      relay: this.relay,
      error: this.error,
      relayUrl: this.d.relayUrl(),
      phones: this.d.store.phones().map((x) => ({ ...x, online: this.online.has(x.id) })),
      pairing: p ? { link: pairLink(this.d.relayUrl(), this.cid, p.secret), expires: p.expires } : null,
    };
  }

  private changed() {
    this.d.onStatus?.(this.status());
  }

  async start() {
    if (this.on) return;
    this.on = true;
    this.cid = await computerIdOf(this.d.store.secret());
    this.connect();
  }

  stop() {
    this.on = false;
    this.pairing = null;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    if (this.ping) clearInterval(this.ping);
    this.ping = null;
    this.stopEvents?.();
    this.stopEvents = null;
    this.online.clear();
    const ws = this.ws;
    this.ws = null;
    try {
      ws?.close(1000);
    } catch {
      /* already closed */
    }
    this.relay = 'off';
    this.changed();
  }

  private connect() {
    if (!this.on) return;
    const Ws = this.d.WebSocket ?? (globalThis.WebSocket as unknown as new (url: string) => WsLike);
    const base = this.d.relayUrl().replace(/^http/, 'ws').replace(/\/+$/, '');
    this.relay = 'connecting';
    this.changed();
    let ws: WsLike;
    try {
      ws = new Ws(`${base}/v1/desk/${this.cid}`);
    } catch (e) {
      return this.lost(String((e as Error).message ?? e));
    }
    this.ws = ws;
    ws.onopen = () => {
      ws.send(JSON.stringify({ t: 'hello', secret: b64u(this.d.store.secret()), v: PROTOCOL }));
    };
    ws.onmessage = (e) => {
      if (typeof e.data !== 'string' || e.data === 'pong') return;
      let f: RelayToDesk;
      try {
        f = JSON.parse(e.data);
      } catch {
        return;
      }
      void this.frame(f).catch((err) => this.d.log?.(`[companion] ${(err as Error).message}`));
    };
    ws.onerror = () => undefined;
    ws.onclose = (e) => {
      if (this.ws !== ws) return;
      this.ws = null;
      this.lost(e?.code === 4003 ? 'the relay did not accept this computer' : e?.code === 4009 ? 'another copy of Reelfold took over' : 'connection lost');
    };
  }

  private lost(why: string) {
    if (this.ping) clearInterval(this.ping);
    this.ping = null;
    this.stopEvents?.();
    this.stopEvents = null;
    this.online.clear();
    if (!this.on) return;
    this.relay = 'offline';
    this.error = why;
    this.changed();
    const wait = Math.min(30_000, 1000 * 2 ** Math.min(this.retry++, 5));
    this.timer = setTimeout(() => this.connect(), wait);
  }

  private sendRaw(v: unknown) {
    if (this.ws && this.ws.readyState === OPEN) this.ws.send(JSON.stringify(v));
  }

  private async frame(f: RelayToDesk) {
    if ('t' in f) {
      if (f.t === 'ready') {
        this.retry = 0;
        this.relay = 'online';
        this.error = null;
        if (this.ping) clearInterval(this.ping);
        this.ping = setInterval(() => this.ws?.readyState === OPEN && this.ws.send('ping'), 25_000);
        this.changed();
      } else if (f.t === 'phone') {
        if (f.online && this.d.store.key(f.device)) this.online.add(f.device);
        else this.online.delete(f.device);
        this.watchEvents();
        this.changed();
      } else if (f.t === 'error') {
        this.d.log?.(`[companion] relay: ${f.code}`);
      }
      return;
    }
    if (!ID_RE.test(f.from) || typeof f.d !== 'string') return;
    if (f.k === 'pair') return this.pairFrame(f.from, f.d);
    const key = await this.deviceKey(f.from);
    if (!key) return; // a removed or unknown phone: nothing is answered
    let m: PhoneMsg & { ts: number; n: string };
    try {
      m = await open<PhoneMsg>(key, f.d, this.cid, f.from, 'p2d');
    } catch {
      return;
    }
    let g = this.guards.get(f.from);
    if (!g) this.guards.set(f.from, (g = new ReplayGuard()));
    if (!g.ok(m, this.now())) return;
    this.d.store.seen(f.from, this.now());
    if (!this.online.has(f.from)) {
      this.online.add(f.from);
      this.watchEvents();
      this.changed();
    }
    // one phone's requests run in order (a preview does not overtake the list that asked for it)
    const prev = this.queue.get(f.from) ?? Promise.resolve();
    const next = prev.then(() => this.handle(f.from, key, m)).catch((e) => this.d.log?.(`[companion] ${(e as Error).message}`));
    this.queue.set(f.from, next);
    await next;
  }

  private async deviceKey(id: string): Promise<CryptoKey | null> {
    const k = this.keys.get(id);
    if (k) return k;
    const raw = this.d.store.key(id);
    if (!raw) return null;
    const key = await aesKey(raw);
    this.keys.set(id, key);
    return key;
  }

  private async reply(device: string, key: CryptoKey, m: DeskMsg) {
    this.sendRaw({ to: device, k: 'dev', d: await seal(key, m, this.cid, device, 'd2p', this.now()) });
  }

  private async handle(device: string, key: CryptoKey, m: PhoneMsg) {
    if (m.op === 'hello') {
      const i = this.d.info();
      return this.reply(device, key, { op: 'hi', reviews: true, variants: true, name: i.name, lang: i.lang, accent: i.accent, v: PROTOCOL });
    }
    if (m.op === 'req') {
      if (typeof m.id !== 'number' || typeof m.p !== 'string' || (m.m !== 'GET' && m.m !== 'POST')) return;
      if (!allowed(m.m, m.p, m.b)) return this.reply(device, key, { op: 'res', id: m.id, s: 403, b: { error: 'not allowed from a phone' } });
      let r: { status: number; body: unknown };
      try {
        r = await this.d.engine(m.m, m.p, m.b);
      } catch (e) {
        r = { status: 502, body: { error: (e as Error).message } };
      }
      await this.reply(device, key, { op: 'res', id: m.id, s: r.status, b: r.body });
      if (m.m === 'POST' && r.status < 300) {
        const phone = this.d.store.phones().find((p) => p.id === device)?.name ?? 'Phone';
        const act = /\/(stop|resume)$/.exec(m.p)?.[1] ?? (m.p.endsWith('/undo') ? 'undo' : 'answer');
        this.d.onAction?.({ kind: act as PhoneAction['kind'], item: /item\/([0-9a-f]{12})/.exec(m.p)?.[1], phone });
      }
      return;
    }
    if (m.op === 'file') {
      if (typeof m.id !== 'number' || !/^[0-9a-f]{12}$/.test(m.item) || typeof m.clip !== 'string' || m.clip.length > 200 || (m.kind !== 'cover' && m.kind !== 'preview')) return;
      let f: { data: Uint8Array; mime: string } | null = null;
      try {
        if (m.variant === undefined || (typeof m.variant === 'string' && m.variant.length <= 4096)) {
          f = await this.d.file(m.item, m.clip, m.kind, m.variant);
        }
      } catch (e) {
        this.d.log?.(`[companion] file: ${(e as Error).message}`);
      }
      if (!f) return this.reply(device, key, { op: 'res', id: m.id, s: 404, b: { error: 'not available' } });
      const n = Math.max(1, Math.ceil(f.data.length / CHUNK_BYTES));
      for (let i = 0; i < n; i++) {
        if (!this.online.has(device)) return; // the phone went away: stop sending
        await this.reply(device, key, { op: 'chunk', id: m.id, i, of: n, mime: f.mime, d: b64u(f.data.subarray(i * CHUNK_BYTES, (i + 1) * CHUNK_BYTES)) });
      }
    }
  }

  // ------------------------------------------------------------------------------------------------- pairing

  /** A fresh QR code (the previous one stops working). */
  async pair(): Promise<CompanionStatus> {
    if (!this.on) await this.start();
    const secret = randomBytes(32);
    this.pairing = { secret, key: await pairKey(secret, this.cid), expires: this.now() + PAIR_TTL_MS };
    this.changed();
    return this.status();
  }

  cancelPairing() {
    this.pairing = null;
    this.changed();
  }

  private async pairFrame(device: string, d: string) {
    const p = this.pairing;
    if (!p || p.expires <= this.now()) return;
    let m: PhoneMsg & { ts: number; n: string };
    try {
      m = await open<PhoneMsg>(p.key, d, this.cid, device, 'p2d');
    } catch {
      return; // not sealed with this QR code's secret
    }
    if (m.op !== 'pair' || typeof m.pub !== 'string' || Math.abs(this.now() - m.ts) > PAIR_TTL_MS) return;
    this.pairing = null; // single use
    const mine = await ecdhKeys();
    const raw = await deviceKeyBytes(mine.privateKey, m.pub, p.secret, this.cid, device);
    this.d.store.add(device, typeof m.name === 'string' ? m.name : 'Phone', raw, this.now());
    this.keys.delete(device);
    this.online.add(device);
    const i = this.d.info();
    this.sendRaw({ to: device, k: 'pair', d: await seal(p.key, { op: 'paired', pub: mine.pub, name: i.name, v: PROTOCOL } satisfies DeskMsg, this.cid, device, 'd2p', this.now()) });
    this.watchEvents();
    this.changed();
    this.d.onAction?.({ kind: 'paired', phone: typeof m.name === 'string' ? m.name : 'Phone' });
  }

  remove(device: string) {
    this.d.store.remove(device);
    this.keys.delete(device);
    this.guards.delete(device);
    this.online.delete(device);
    this.sendRaw({ t: 'drop', device });
    this.watchEvents();
    this.changed();
  }

  // -------------------------------------------------------------------------------------------- live events

  private watchEvents() {
    if (this.online.size && !this.stopEvents) {
      let last = 0;
      let pending: ReturnType<typeof setTimeout> | null = null;
      let nextType = '';
      const fire = () => {
        const type = nextType;
        last = this.now();
        pending = null;
        for (const dev of this.online) void this.deviceKey(dev).then((k) => k && this.reply(dev, k, { op: 'ev', type }));
      };
      const stop = this.d.events((type) => {
        if (!PHONE_EVENTS.has(type)) return;
        // at most one nudge a second: a busy run sends many status events
        // A status pulse must not swallow the event that invalidates a preview.
        if (!pending || type === 'output-render' || type === 'output-edit' || type === 'run-exit') nextType = type;
        if (pending) return;
        const wait = Math.max(0, 1000 - (this.now() - last));
        pending = setTimeout(fire, wait);
      });
      this.stopEvents = () => {
        if (pending) clearTimeout(pending);
        stop();
      };
    } else if (!this.online.size && this.stopEvents) {
      this.stopEvents();
      this.stopEvents = null;
    }
  }
}
