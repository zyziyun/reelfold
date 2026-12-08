// The local value ledger (shared/ledger.ts + main/ledger.ts): only timestamps, ids and small integers are kept, a
// broken line never breaks the page, and the numbers on "Your numbers" come out of the events as defined.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { cleanEvent, clipKey, summarize, type LedgerEvent } from '../../src/shared/ledger';
import { Ledger } from '../../src/main/ledger';

const P = '0123456789ab';
const Q = 'abcdef012345';
const MIN = 60000;
const DAY = 86400000;

describe('ledger events', () => {
  it('keeps the four shapes and drops text, paths and unknown fields', () => {
    expect(cleanEvent({ ev: 'make', t: 1000, p: P, prompt: 'my secret idea' })).toEqual({ ev: 'make', t: 1000, p: P });
    expect(cleanEvent({ ev: 'edit', t: 1000, p: P, c: clipKey('A_换圈子') })).toEqual({ ev: 'edit', t: 1000, p: P, c: clipKey('A_换圈子') });
    expect(cleanEvent({ ev: 'ready', t: 1000, p: P, c: clipKey('s001'), via: 'export', qc: 1, file: '/Users/x/a.mp4' })).toEqual({ ev: 'ready', t: 1000, p: P, c: clipKey('s001'), via: 'export', qc: 1 });
    expect(cleanEvent({ ev: 'edit', t: 1000, p: P, c: 'A_换圈子' })).toBeNull(); // a raw clip id (can carry words)
    expect(cleanEvent({ ev: 'make', t: 1000, p: '/Users/x' })).toBeNull();
    expect(cleanEvent({ ev: 'ready', t: 1000, p: P, c: clipKey('s1'), via: 'upload' })).toBeNull();
    expect(cleanEvent({ ev: 'active', t: 1000, p: P, c: clipKey('s1'), s: 99999 })).toMatchObject({ s: 600 });
    expect(cleanEvent({ ev: 'active', t: 1000, p: P, c: clipKey('s1'), s: 0 })).toBeNull();
    expect(cleanEvent('make')).toBeNull();
  });
  it('a clip id becomes 8 hex characters, the same every time', () => {
    expect(clipKey('s001')).toMatch(/^[0-9a-f]{8}$/);
    expect(clipKey('s001')).toBe(clipKey('s001'));
    expect(clipKey('s001')).not.toBe(clipKey('s002'));
  });
});

describe('ledger file', () => {
  it('appends, reads back, and skips a broken line', () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ledger-'));
    const l = new Ledger(dir);
    expect(l.read()).toEqual([]);
    expect(l.add({ ev: 'make', t: 5, p: P })).toBe(true);
    expect(l.add({ ev: 'make', t: 5, p: 'nope' })).toBe(false);
    fs.appendFileSync(l.file, '{not json\n');
    expect(l.add({ ev: 'edit', t: 6, p: P, c: clipKey('s1') })).toBe(true);
    expect(l.read().map((e) => e.ev)).toEqual(['make', 'edit']);
    expect(fs.readFileSync(l.file, 'utf8')).not.toMatch(/\//);
  });
});

describe('your numbers', () => {
  const t0 = Date.UTC(2026, 11, 1, 9);
  const a = clipKey('s001');
  const b = clipKey('s002');
  const events: LedgerEvent[] = [
    { ev: 'make', t: t0, p: 'aaaaaaaaaaaa' },
    { ev: 'active', t: t0 + 20 * MIN, p: P, c: a, s: 120 },
    { ev: 'edit', t: t0 + 21 * MIN, p: P, c: a },
    { ev: 'edit', t: t0 + 22 * MIN, p: P, c: a },
    { ev: 'ready', t: t0 + 30 * MIN, p: P, c: a, via: 'export', qc: 0 },
    { ev: 'edit', t: t0 + 31 * MIN, p: P, c: a }, // after it was ready: not counted
    { ev: 'ready', t: t0 + 32 * MIN, p: P, c: b, via: 'schedule', qc: 1 },
    { ev: 'ready', t: t0 + 40 * MIN, p: P, c: b, via: 'export', qc: 0 }, // only the first ready counts
    { ev: 'make', t: t0 + DAY, p: 'bbbbbbbbbbbb' },
    { ev: 'active', t: t0 + DAY + 10 * MIN, p: Q, c: a, s: 600 }, // never ready: not per finished video
  ];
  const projects = [
    { id: P, created: t0 + MIN },
    { id: Q, created: t0 + DAY + MIN },
    { id: '999999999999', created: t0 - 30 * DAY }, // before the ledger: left out
  ];
  it('first postable, the usual wait, active minutes, as-is share, edits, QC overrides', () => {
    const s = summarize(events, projects, [], t0 + 2 * DAY);
    expect(s.made).toBe(2);
    expect(s.ready).toBe(2);
    expect(s.firstMin).toBe(30);
    expect(s.medianMin).toBe(29); // P started at t0 + 1 min, first ready at + 30 min
    expect(s.activePerVideo).toBe(1); // 120 s over 2 postable videos
    expect(s.asIs).toBe(1); // s002 had no edit before it was ready
    expect(s.editsPerVideo).toBe(1); // (2 + 0) / 2
    expect(s.qcOverrides).toBe(1);
  });
  it('posted within 7 days counts projects old enough or already out', () => {
    const posts = [{ item: P, state: 'posted', posted_at: new Date(t0 + 3 * DAY).toISOString() }, { item: Q, state: 'scheduled' }];
    const early = summarize(events, projects, posts, t0 + 4 * DAY);
    expect([early.posted7, early.posted7Of]).toEqual([1, 1]); // Q is not a week old and not out yet
    const later = summarize(events, projects, posts, t0 + 10 * DAY);
    expect([later.posted7, later.posted7Of]).toEqual([1, 2]);
  });
  it('an empty ledger says nothing yet', () => {
    const s = summarize([], projects, []);
    expect(s).toMatchObject({ made: 0, ready: 0, firstMin: null, medianMin: null, activePerVideo: null, editsPerVideo: null, posted7Of: 0 });
  });
});
