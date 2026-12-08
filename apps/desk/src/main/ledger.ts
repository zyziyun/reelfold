// The local value ledger: an append-only <userData>/ledger.jsonl with the events of shared/ledger.ts. Local only:
// no code path sends it anywhere (the App Store "Data Not Collected" label stays true). A line that does not parse
// as an event is skipped on read, so a hand-edited or truncated file never breaks the page.
import fs from 'node:fs';
import path from 'node:path';
import { cleanEvent, type LedgerEvent } from '../shared/ledger';

/** Past this size the oldest half is dropped on the next write (years of normal use stay far below it). */
const MAX_BYTES = 4 * 1024 * 1024;

export class Ledger {
  readonly file: string;

  constructor(dir: string) {
    this.file = path.join(dir, 'ledger.jsonl');
  }

  add(x: unknown): boolean {
    const e = cleanEvent(x);
    if (!e) return false;
    try {
      fs.mkdirSync(path.dirname(this.file), { recursive: true });
      this.trim();
      fs.appendFileSync(this.file, JSON.stringify(e) + '\n');
      return true;
    } catch {
      return false; // a read-only profile: the numbers just stay where they were
    }
  }

  read(): LedgerEvent[] {
    let raw: string;
    try {
      raw = fs.readFileSync(this.file, 'utf8');
    } catch {
      return [];
    }
    const out: LedgerEvent[] = [];
    for (const line of raw.split('\n')) {
      if (!line.trim()) continue;
      try {
        const e = cleanEvent(JSON.parse(line));
        if (e) out.push(e);
      } catch {
        /* a broken line */
      }
    }
    return out;
  }

  private trim() {
    let size: number;
    try {
      size = fs.statSync(this.file).size;
    } catch {
      return;
    }
    if (size < MAX_BYTES) return;
    const lines = fs.readFileSync(this.file, 'utf8').split('\n').filter(Boolean);
    const tmp = this.file + '.tmp';
    fs.writeFileSync(tmp, lines.slice(Math.floor(lines.length / 2)).join('\n') + '\n');
    fs.renameSync(tmp, this.file);
  }
}
