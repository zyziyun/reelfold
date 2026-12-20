// The phone side of the companion: pairs from the QR link, keeps the device key in IndexedDB (non-extractable), and
// talks to the desktop through the relay with sealed messages (shared/companion/protocol.ts).
import {
  aesKey,
  deviceKeyBytes,
  ecdhKeys,
  newId,
  open,
  pairKey,
  parsePairHash,
  PROTOCOL,
  seal,
  type DeskMsg,
  type PhoneMsg,
  type RelayToPhone,
} from '../shared/companion/protocol';

export interface Paired {
  computerId: string;
  deviceId: string;
  key: CryptoKey;
  name: string;
}

export type Phase = 'unpaired' | 'pairing' | 'pairFailed' | 'connecting' | 'online' | 'offline' | 'removed';

export interface DeskInfo {
  reviews?: boolean;
  variants?: boolean;
  name: string;
  lang: string;
  accent: string;
}

// ------------------------------------------------------------------------------------------------- storage

const DB = 'reelfold-remote';

function db(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore('kv');
    r.onsuccess = () => resolve(r.result);
    r.onerror = () => reject(r.error);
  });
}

async function kv<T>(mode: IDBTransactionMode, f: (s: IDBObjectStore) => IDBRequest): Promise<T> {
  const d = await db();
  return new Promise<T>((resolve, reject) => {
    const req = f(d.transaction('kv', mode).objectStore('kv'));
    req.onsuccess = () => resolve(req.result as T);
    req.onerror = () => reject(req.error);
  });
}

export const loadPaired = () => kv<Paired | undefined>('readonly', (s) => s.get('paired'));
export const savePaired = (p: Paired) => kv<void>('readwrite', (s) => s.put(p, 'paired'));
export const forgetPaired = () => kv<void>('readwrite', (s) => s.delete('paired'));

function deviceName(): string {
  const ua = navigator.userAgent;
  if (/iPhone/.test(ua)) return 'iPhone';
  if (/iPad/.test(ua)) return 'iPad';
  if (/Android/.test(ua)) return 'Android phone';
  return 'Phone';
}

// -------------------------------------------------------------------------------------------------- client

type Pending = { resolve: (v: { s: number; b: unknown }) => void; reject: (e: Error) => void; timer: ReturnType<typeof setTimeout> };
type FileJob = { parts: string[]; got: number; mime: string; resolve: (b: Blob) => void; reject: (e: Error) => void; timer: ReturnType<typeof setTimeout> };

export class RemoteClient {
  phase: Phase = 'connecting';
  desk: DeskInfo | null = null;
  get reviewPrefix() { return this.paired ? 'review.' + this.paired.deviceId + '.' : ''; }
  private paired: Paired | null = null;
  private ws: WebSocket | null = null;
  private seq = 1;
  private pending = new Map<number, Pending>();
  private files = new Map<number, FileJob>();
  private subs = new Set<() => void>();
  private evSubs = new Set<(type: string) => void>();
  private retry = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private ping: ReturnType<typeof setInterval> | null = null;

  constructor(private readonly origin = location.origin) {}

  subscribe(f: () => void) {
    this.subs.add(f);
    return () => void this.subs.delete(f);
  }

  onEvent(f: (type: string) => void) {
    this.evSubs.add(f);
    return () => void this.evSubs.delete(f);
  }

  private set(p: Phase) {
    this.phase = p;
    this.subs.forEach((f) => f());
  }

  private wsUrl(cid: string, did: string) {
    return `${this.origin.replace(/^http/, 'ws')}/v1/phone/${cid}/${did}`;
  }

  /** Start: a QR link in the address bar pairs first; otherwise the saved pairing connects. */
  async start() {
    const link = parsePairHash(location.hash);
    if (link) {
      history.replaceState(null, '', location.pathname + location.search); // the secret leaves the address bar
      return this.pair(link.computerId, link.pairSecret);
    }
    this.paired = (await loadPaired()) ?? null;
    if (!this.paired) return this.set('unpaired');
    this.connect();
  }

  private async pair(cid: string, secret: Uint8Array<ArrayBuffer>) {
    this.set('pairing');
    const did = newId();
    const pk = await pairKey(secret, cid);
    const mine = await ecdhKeys();
    const ws = new WebSocket(this.wsUrl(cid, did));
    const fail = () => {
      ws.close();
      this.set('pairFailed');
    };
    const timer = setTimeout(fail, 30_000);
    let sent = false;
    ws.onmessage = async (e) => {
      if (typeof e.data !== 'string' || e.data === 'pong') return;
      const f = JSON.parse(e.data) as RelayToPhone;
      if ('t' in f && f.t === 'desk') {
        if (!f.online) {
          clearTimeout(timer);
          ws.close();
          return this.set('offline');
        }
        if (sent) return;
        sent = true;
        ws.send(JSON.stringify({ k: 'pair', d: await seal(pk, { op: 'pair', pub: mine.pub, name: deviceName(), v: PROTOCOL } satisfies PhoneMsg, cid, did, 'p2d') }));
        return;
      }
      if ('k' in f && f.k === 'pair') {
        try {
          const m = await open<DeskMsg>(pk, f.d, cid, did, 'd2p');
          if (m.op !== 'paired') return;
          const raw = await deviceKeyBytes(mine.privateKey, m.pub, secret, cid, did);
          const key = await aesKey(raw, false);
          raw.fill(0);
          this.paired = { computerId: cid, deviceId: did, key, name: m.name };
          await savePaired(this.paired);
          clearTimeout(timer);
          ws.onclose = null;
          ws.close();
          this.connect();
        } catch {
          clearTimeout(timer);
          fail();
        }
      }
    };
    ws.onclose = () => {
      clearTimeout(timer);
      if (this.phase === 'pairing') this.set('pairFailed');
    };
  }

  connect() {
    const p = this.paired;
    if (!p) return this.set('unpaired');
    if (this.timer) clearTimeout(this.timer);
    this.set(this.phase === 'online' ? 'online' : 'connecting');
    const ws = new WebSocket(this.wsUrl(p.computerId, p.deviceId));
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 0;
      if (this.ping) clearInterval(this.ping);
      this.ping = setInterval(() => ws.readyState === WebSocket.OPEN && ws.send('ping'), 25_000);
    };
    ws.onmessage = (e) => {
      if (typeof e.data !== 'string' || e.data === 'pong') return;
      void this.frame(JSON.parse(e.data) as RelayToPhone);
    };
    ws.onclose = (e) => {
      if (this.ws !== ws) return;
      this.ws = null;
      if (this.ping) clearInterval(this.ping);
      this.failAll(new Error('connection lost'));
      if (e.code === 4004) {
        void forgetPaired();
        this.paired = null;
        return this.set('removed');
      }
      if (this.phase !== 'offline') this.set('connecting');
      const wait = Math.min(15_000, 500 * 2 ** Math.min(this.retry++, 5));
      this.timer = setTimeout(() => this.connect(), wait);
    };
  }

  /** the page came back to the front: reconnect at once instead of waiting for the backoff */
  wake() {
    if (this.paired && !this.ws) this.connect();
  }

  private failAll(e: Error) {
    for (const [, p] of this.pending) {
      clearTimeout(p.timer);
      p.reject(e);
    }
    this.pending.clear();
    for (const [, f] of this.files) {
      clearTimeout(f.timer);
      f.reject(e);
    }
    this.files.clear();
  }

  private async frame(f: RelayToPhone) {
    const p = this.paired;
    if (!p) return;
    if ('t' in f) {
      if (f.t === 'desk') {
        if (f.online) {
          this.set('online');
          void this.send({ op: 'hello' });
        } else {
          this.failAll(new Error('computer offline'));
          this.set('offline');
        }
      } else if (f.t === 'error' && f.code === 'daily-limit') {
        this.failAll(new Error('daily-limit'));
      }
      return;
    }
    if (f.k !== 'dev') return;
    let m: DeskMsg;
    try {
      m = await open<DeskMsg>(p.key, f.d, p.computerId, p.deviceId, 'd2p');
    } catch {
      return;
    }
    if (m.op === 'hi') {
      this.desk = { reviews: m.reviews === true, variants: m.variants === true, name: m.name, lang: m.lang, accent: m.accent };
      this.subs.forEach((s) => s());
    } else if (m.op === 'res') {
      const q = this.pending.get(m.id);
      if (q) {
        this.pending.delete(m.id);
        clearTimeout(q.timer);
        q.resolve({ s: m.s, b: m.b });
      }
      const fj = this.files.get(m.id);
      if (fj) {
        this.files.delete(m.id);
        clearTimeout(fj.timer);
        fj.reject(new Error((m.b as { error?: string })?.error ?? 'not available'));
      }
    } else if (m.op === 'chunk') {
      const fj = this.files.get(m.id);
      if (!fj) return;
      fj.parts[m.i] = m.d;
      fj.mime = m.mime;
      fj.got++;
      if (fj.got === m.of) {
        this.files.delete(m.id);
        clearTimeout(fj.timer);
        const bytes = fj.parts.map((d) => {
          const bin = atob(d.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (d.length % 4)) % 4));
          const u = new Uint8Array(bin.length);
          for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
          return u;
        });
        fj.resolve(new Blob(bytes, { type: fj.mime }));
      }
    } else if (m.op === 'ev') {
      this.evSubs.forEach((s) => s(m.type));
    }
  }

  private async send(m: PhoneMsg) {
    const p = this.paired;
    if (!p || !this.ws || this.ws.readyState !== WebSocket.OPEN) throw new Error('not connected');
    this.ws.send(JSON.stringify({ k: 'dev', d: await seal(p.key, m, p.computerId, p.deviceId, 'p2d') }));
  }

  /** an engine call through the desktop (only the allow-listed ones work) */
  async req<T>(m: 'GET' | 'POST', path: string, body?: unknown): Promise<T> {
    const id = this.seq++;
    const r = await new Promise<{ s: number; b: unknown }>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error('timeout'));
      }, 60_000);
      this.pending.set(id, { resolve, reject, timer });
      this.send(body === undefined ? { op: 'req', id, m, p: path } : { op: 'req', id, m, p: path, b: body }).catch((e) => {
        clearTimeout(timer);
        this.pending.delete(id);
        reject(e);
      });
    });
    if (r.s >= 400) throw new Error((r.b as { error?: string })?.error ?? `error ${r.s}`);
    return r.b as T;
  }

  /** a clip's cover or small preview, as a Blob */
  file(item: string, clip: string, kind: 'cover' | 'preview', variant?: string): Promise<Blob> {
    const id = this.seq++;
    return new Promise<Blob>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.files.delete(id);
        reject(new Error('timeout'));
      }, kind === 'preview' ? 300_000 : 60_000);
      this.files.set(id, { parts: [], got: 0, mime: '', resolve, reject, timer });
      this.send({ op: 'file', id, item, clip, kind, variant }).catch((e) => {
        clearTimeout(timer);
        this.files.delete(id);
        reject(e);
      });
    });
  }
}
