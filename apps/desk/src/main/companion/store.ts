// Phone companion: this computer's relay identity and its paired phones, in <userData>/companion.json. The computer
// secret and each phone's key are encrypted with Electron safeStorage (OS keychain) when it is available; where it
// is not (Linux without a keyring, tests) they are written as is, in a file only this user can read.
import fs from 'node:fs';
import path from 'node:path';
import { b64u, randomBytes, unb64u } from '../../shared/companion/protocol';
import type { Crypto } from '../secrets';

export interface PairedPhone {
  id: string;
  name: string;
  pairedAt: number;
  lastSeen: number | null;
}

interface FileShape {
  v: 1;
  secret: string;
  phones: (PairedPhone & { key: string })[];
}

export const MAX_PHONES = 3;

export class CompanionStore {
  private readonly file: string;
  private data: FileShape | null = null;

  constructor(
    dir: string,
    private readonly crypto: Crypto | null,
  ) {
    this.file = path.join(dir, 'companion.json');
  }

  private seal(raw: Uint8Array): string {
    const s = b64u(raw);
    if (this.crypto?.isEncryptionAvailable()) return 'k:' + this.crypto.encryptString(s).toString('base64');
    return 'p:' + s;
  }

  private unseal(v: string): Uint8Array<ArrayBuffer> {
    if (v.startsWith('k:')) {
      if (!this.crypto?.isEncryptionAvailable()) throw new Error('keychain unavailable');
      return unb64u(this.crypto.decryptString(Buffer.from(v.slice(2), 'base64')));
    }
    if (v.startsWith('p:')) return unb64u(v.slice(2));
    throw new Error('bad stored key');
  }

  private load(): FileShape {
    if (this.data) return this.data;
    try {
      const raw = JSON.parse(fs.readFileSync(this.file, 'utf8')) as FileShape;
      if (raw?.v === 1 && typeof raw.secret === 'string' && Array.isArray(raw.phones)) {
        this.unseal(raw.secret); // a secret this keychain cannot open: start over (phones pair again)
        return (this.data = raw);
      }
    } catch {
      /* first use, or unreadable */
    }
    this.data = { v: 1, secret: this.seal(randomBytes(32)), phones: [] };
    this.save();
    return this.data;
  }

  private save() {
    if (!this.data) return;
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    const tmp = this.file + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(this.data, null, 1), { mode: 0o600 });
    fs.renameSync(tmp, this.file);
  }

  secret(): Uint8Array<ArrayBuffer> {
    return this.unseal(this.load().secret);
  }

  phones(): PairedPhone[] {
    return this.load().phones.map(({ key: _k, ...p }) => p);
  }

  key(id: string): Uint8Array<ArrayBuffer> | null {
    const p = this.load().phones.find((x) => x.id === id);
    if (!p) return null;
    try {
      return this.unseal(p.key);
    } catch {
      return null;
    }
  }

  /** A new phone (the oldest one gives way past MAX_PHONES). */
  add(id: string, name: string, key: Uint8Array, now = Date.now()) {
    const d = this.load();
    d.phones = d.phones.filter((p) => p.id !== id);
    d.phones.push({ id, name: name.slice(0, 60) || 'Phone', pairedAt: now, lastSeen: now, key: this.seal(key) });
    while (d.phones.length > MAX_PHONES) d.phones.shift();
    this.save();
  }

  remove(id: string): boolean {
    const d = this.load();
    const n = d.phones.length;
    d.phones = d.phones.filter((p) => p.id !== id);
    this.save();
    return d.phones.length !== n;
  }

  seen(id: string, now = Date.now()) {
    const p = this.load().phones.find((x) => x.id === id);
    if (!p) return;
    // written at most once a minute
    if (p.lastSeen && now - p.lastSeen < 60_000) return;
    p.lastSeen = now;
    this.save();
  }

  /** Turn off for good: a new computer id next time, every phone must pair again. */
  reset() {
    this.data = { v: 1, secret: this.seal(randomBytes(32)), phones: [] };
    this.save();
  }
}
