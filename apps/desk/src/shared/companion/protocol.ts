// Phone companion: the end-to-end protocol between the desktop app and a paired phone (pure WebCrypto: the same
// file runs in Electron main, in the phone web app and in tests). The relay (apps/relay) only passes the sealed
// strings along and never holds a key.
//
//   computer id   = first 22 chars of base64url(SHA-256("reelfold-computer-v1" || desk secret)); the desk proves it
//                   owns the id by sending its secret to the relay, which re-hashes it (the phone never sees it)
//   pairing       = the QR code carries the computer id and a one-time pairing secret P (32 random bytes) after '#'
//                   (never sent to a server). pairKey = HKDF(P). The phone sends {op: pair, pub} sealed with
//                   pairKey; the desk answers {op: paired, pub}; both run ECDH P-256 and derive the device key
//                   HKDF(shared, salt P, info computer|device). P is then forgotten: a later photo of the QR is useless.
//   every message = AES-256-GCM, random 96-bit IV, additional data "<computer>|<device>|<direction>" (a message cannot
//                   be replayed in the other direction or to another phone); the plaintext carries ts + a random
//                   nonce n, and the desk drops stale or repeated ones (ReplayGuard).

export const ID_RE = /^[A-Za-z0-9_-]{22}$/;
export const PROTOCOL = 1;
/** how long a pairing QR code works */
export const PAIR_TTL_MS = 5 * 60_000;
/** messages older (or newer) than this are dropped */
export const MAX_SKEW_MS = 5 * 60_000;
/** raw bytes per file chunk (base64 + sealing keeps one message well under the relay's 1 MiB) */
export const CHUNK_BYTES = 192 * 1024;

export type Direction = 'p2d' | 'd2p';

const enc = new TextEncoder();
const dec = new TextDecoder();
const subtle = () => globalThis.crypto.subtle;

export function b64u(bytes: Uint8Array): string {
  let s = '';
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function unb64u(s: string): Uint8Array<ArrayBuffer> {
  if (!/^[A-Za-z0-9_-]*$/.test(s)) throw new Error('bad base64url');
  const bin = atob(s.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (s.length % 4)) % 4));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export function randomBytes(n: number): Uint8Array<ArrayBuffer> {
  return globalThis.crypto.getRandomValues(new Uint8Array(n));
}

/** a fresh 22-char id (128 bits) */
export function newId(): string {
  return b64u(randomBytes(16)).slice(0, 22);
}

export async function computerIdOf(deskSecret: Uint8Array): Promise<string> {
  const pre = enc.encode('reelfold-computer-v1');
  const buf = new Uint8Array(pre.length + deskSecret.length);
  buf.set(pre);
  buf.set(deskSecret, pre.length);
  return b64u(new Uint8Array(await subtle().digest('SHA-256', buf))).slice(0, 22);
}

async function hkdf(ikm: Uint8Array<ArrayBuffer>, salt: Uint8Array<ArrayBuffer>, info: string): Promise<Uint8Array<ArrayBuffer>> {
  const k = await subtle().importKey('raw', ikm, 'HKDF', false, ['deriveBits']);
  return new Uint8Array(await subtle().deriveBits({ name: 'HKDF', hash: 'SHA-256', salt, info: enc.encode(info) }, k, 256));
}

export function aesKey(raw: Uint8Array<ArrayBuffer>, extractable = false): Promise<CryptoKey> {
  return subtle().importKey('raw', raw, { name: 'AES-GCM' }, extractable, ['encrypt', 'decrypt']);
}

export async function pairKey(pairSecret: Uint8Array<ArrayBuffer>, computerId: string): Promise<CryptoKey> {
  return aesKey(await hkdf(pairSecret, enc.encode('reelfold-pair-v1'), computerId));
}

export interface EcdhPair {
  privateKey: CryptoKey;
  /** uncompressed P-256 point, base64url */
  pub: string;
}

export async function ecdhKeys(): Promise<EcdhPair> {
  const kp = (await subtle().generateKey({ name: 'ECDH', namedCurve: 'P-256' }, false, ['deriveBits'])) as CryptoKeyPair;
  return { privateKey: kp.privateKey, pub: b64u(new Uint8Array(await subtle().exportKey('raw', kp.publicKey))) };
}

/** The device key both sides derive after pairing: raw 32 bytes (the desk stores them; the phone imports them
 * non-extractable). */
export async function deviceKeyBytes(mine: CryptoKey, theirPub: string, pairSecret: Uint8Array<ArrayBuffer>, computerId: string, deviceId: string): Promise<Uint8Array<ArrayBuffer>> {
  const pub = await subtle().importKey('raw', unb64u(theirPub), { name: 'ECDH', namedCurve: 'P-256' }, false, []);
  const shared = new Uint8Array(await subtle().deriveBits({ name: 'ECDH', public: pub }, mine, 256));
  return hkdf(shared, pairSecret, `reelfold-device-v1|${computerId}|${deviceId}`);
}

const aad = (computerId: string, deviceId: string, dir: Direction) => enc.encode(`${computerId}|${deviceId}|${dir}`);

export interface Stamped {
  ts: number;
  n: string;
}

/** obj (+ ts, n) -> base64url(iv || ciphertext); ts and n are reserved: no payload may use them */
export async function seal(key: CryptoKey, obj: object, computerId: string, deviceId: string, dir: Direction, now = Date.now()): Promise<string> {
  const iv = randomBytes(12);
  const pt = enc.encode(JSON.stringify({ ...obj, ts: now, n: b64u(randomBytes(9)) }));
  const ct = new Uint8Array(await subtle().encrypt({ name: 'AES-GCM', iv, additionalData: aad(computerId, deviceId, dir) }, key, pt));
  const out = new Uint8Array(12 + ct.length);
  out.set(iv);
  out.set(ct, 12);
  return b64u(out);
}

/** throws on a wrong key, a tampered message or the wrong direction / phone */
export async function open<T = Record<string, unknown>>(key: CryptoKey, sealed: string, computerId: string, deviceId: string, dir: Direction): Promise<T & Stamped> {
  const buf = unb64u(sealed);
  if (buf.length < 12 + 16) throw new Error('short message');
  const pt = await subtle().decrypt({ name: 'AES-GCM', iv: buf.subarray(0, 12), additionalData: aad(computerId, deviceId, dir) }, key, buf.subarray(12));
  const v = JSON.parse(dec.decode(pt)) as T & Stamped;
  if (!v || typeof v !== 'object' || typeof v.ts !== 'number' || typeof v.n !== 'string') throw new Error('bad message');
  return v;
}

/** Drops messages outside the clock window and nonces seen before (kept for the window, capped). */
export class ReplayGuard {
  private seen = new Map<string, number>();
  constructor(
    private readonly skew = MAX_SKEW_MS,
    private readonly cap = 5000,
  ) {}

  ok(m: Stamped, now = Date.now()): boolean {
    if (Math.abs(now - m.ts) > this.skew) return false;
    if (this.seen.has(m.n)) return false;
    this.seen.set(m.n, m.ts);
    if (this.seen.size > this.cap) {
      for (const [n, ts] of this.seen) {
        if (this.seen.size <= this.cap / 2 && Math.abs(now - ts) <= this.skew) break;
        this.seen.delete(n);
      }
    }
    return true;
  }
}

/** The QR / link: https://<relay>/#<computer>.<pairing secret> */
export function pairLink(relayOrigin: string, computerId: string, pairSecret: Uint8Array): string {
  return `${relayOrigin.replace(/\/+$/, '')}/#${computerId}.${b64u(pairSecret)}`;
}

export function parsePairHash(hash: string): { computerId: string; pairSecret: Uint8Array<ArrayBuffer> } | null {
  const m = /^#?([A-Za-z0-9_-]{22})\.([A-Za-z0-9_-]{43})$/.exec(hash);
  if (!m) return null;
  return { computerId: m[1], pairSecret: unb64u(m[2]) };
}

// ------------------------------------------------------------------------------------------------ relay frames
// What travels over the relay WebSockets (JSON text). k: 'pair' = sealed with the pairing key, 'dev' = device key.

/** desk -> relay */
export type DeskFrame = { t: 'hello'; secret: string; v: number } | { to: string; k: 'pair' | 'dev'; d: string } | { t: 'drop'; device: string };
/** relay -> desk */
export type RelayToDesk = { t: 'ready' } | { t: 'phone'; device: string; online: boolean } | { from: string; k: 'pair' | 'dev'; d: string } | { t: 'error'; code: string };
/** phone -> relay */
export type PhoneFrame = { k: 'pair' | 'dev'; d: string };
/** relay -> phone */
export type RelayToPhone = { t: 'desk'; online: boolean } | { k: 'pair' | 'dev'; d: string } | { t: 'error'; code: string };

// --------------------------------------------------------------------------------------------- sealed payloads

export type PhoneMsg =
  | { op: 'pair'; pub: string; name: string; v: number }
  | { op: 'req'; id: number; m: 'GET' | 'POST'; p: string; b?: unknown }
  | { op: 'file'; id: number; item: string; clip: string; kind: 'cover' | 'preview'; variant?: string }
  | { op: 'hello' };

export type DeskMsg =
  | { op: 'paired'; pub: string; name: string; v: number }
  | { op: 'res'; id: number; s: number; b: unknown }
  | { op: 'chunk'; id: number; i: number; of: number; mime: string; d: string }
  | { op: 'ev'; type: string }
  | { op: 'hi'; reviews?: boolean; variants?: boolean; name: string; lang: string; accent: string; v: number };
