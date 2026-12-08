// The local value ledger ("Your numbers"): a few events kept in <userData>/ledger.jsonl on this Mac only. Nothing
// here is ever sent anywhere (no network call reads the file), so the App Store "Data Not Collected" label stays
// true. Each event is a timestamp, the project's random id, a short hash of the clip id and small integers: never
// a path, a title, a prompt or any other text.
//   make    she pressed Make it (Home / the Studio composer); `p` is the request's id (it becomes one or more
//           projects: their own start time comes from the project list, not from here)
//   edit    an edit she made or accepted on clip `c` (the transcript, the timeline, an AI change she applied)
//   ready   clip `c` was judged postable: exported from the editor, scheduled, or approved in a review; `qc` = the
//           checks had flagged it (red or yellow) and she shipped it anyway
//   active  `s` seconds she was actively working on clip `c` in the editor (input in the last minute, window shown)
// Pure: shared by main (validation, storage) and the renderer (the page's numbers) and tests.

export type ReadyVia = 'export' | 'schedule' | 'approve';

export type LedgerEvent =
  | { ev: 'make'; t: number; p: string }
  | { ev: 'edit'; t: number; p: string; c: string }
  | { ev: 'ready'; t: number; p: string; c: string; via: ReadyVia; qc: 0 | 1 }
  | { ev: 'active'; t: number; p: string; c: string; s: number };

const PROJECT = /^[0-9a-f]{12}$/;
const CLIP = /^[0-9a-f]{8}$/;
const VIA: ReadyVia[] = ['export', 'schedule', 'approve'];
/** one active-time event never claims more than this (a flush every 30 s; a sleeping laptop must not add hours) */
export const ACTIVE_MAX_S = 600;

/** A clip id (a job id like s001, or a file stem that can carry words) as 8 hex characters (FNV-1a). */
export function clipKey(clip: string): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < clip.length; i++) {
    h ^= clip.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h.toString(16).padStart(8, '0');
}

/** The event as stored, or null when it is not one of the four shapes (unknown fields are dropped). */
export function cleanEvent(x: unknown): LedgerEvent | null {
  if (!x || typeof x !== 'object') return null;
  const o = x as Record<string, unknown>;
  const t = typeof o.t === 'number' && Number.isFinite(o.t) && o.t > 0 ? Math.round(o.t) : null;
  const p = typeof o.p === 'string' && PROJECT.test(o.p) ? o.p : null;
  if (!t || !p) return null;
  if (o.ev === 'make') return { ev: 'make', t, p };
  const c = typeof o.c === 'string' && CLIP.test(o.c) ? o.c : null;
  if (!c) return null;
  if (o.ev === 'edit') return { ev: 'edit', t, p, c };
  if (o.ev === 'ready') return VIA.includes(o.via as ReadyVia) ? { ev: 'ready', t, p, c, via: o.via as ReadyVia, qc: o.qc === 1 ? 1 : 0 } : null;
  if (o.ev === 'active') {
    const s = typeof o.s === 'number' && Number.isFinite(o.s) ? Math.round(o.s) : 0;
    return s > 0 ? { ev: 'active', t, p, c, s: Math.min(s, ACTIVE_MAX_S) } : null;
  }
  return null;
}

/** What the page needs of a project: its id and when it was made (ms). */
export interface ProjectFact {
  id: string;
  created: number | null;
}

/** What the page needs of a calendar post: whose clip it is, and whether / when it went out. */
export interface PostFact {
  item: string;
  state: string;
  posted_at?: string | null;
}

export interface LedgerSummary {
  /** requests sent with Make it */
  made: number;
  /** clips judged postable (first time each) */
  ready: number;
  /** minutes from her first Make it to her first postable video (null: not there yet) */
  firstMin: number | null;
  /** the median minutes from a project's start to its first postable video */
  medianMin: number | null;
  /** her active editing minutes per postable video (null: none yet) */
  activePerVideo: number | null;
  /** postable videos with no edit before they were ready / those with an edit count */
  asIs: number;
  /** mean edits per postable video */
  editsPerVideo: number | null;
  /** projects posted within 7 days of Make it, out of those 7 days old or already posted */
  posted7: number;
  posted7Of: number;
  /** videos the checks flagged (red or yellow) that she judged postable anyway */
  qcOverrides: number;
}

const DAY = 86400000;

function median(xs: number[]): number | null {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

const minutes = (ms: number) => Math.max(0, Math.round((ms / 60000) * 10) / 10);

/** ``projects``: the project list; only projects made since the ledger's first event count (older ones have no
 * history here). */
export function summarize(events: LedgerEvent[], projects: ProjectFact[], posts: PostFact[], now = Date.now()): LedgerSummary {
  const evs = [...events].sort((a, b) => a.t - b.t);
  const since = evs.length ? evs[0].t : now;
  const made = new Map<string, number>(); // project -> its start (ms)
  for (const x of projects) if (x.created && x.created >= since - 60000) made.set(x.id, x.created);
  const requests = new Set<string>();
  const firstReady = new Map<string, Extract<LedgerEvent, { ev: 'ready' }>>(); // p/c -> its first ready
  const projectReady = new Map<string, number>();
  const edits = new Map<string, number>(); // p/c -> edits before its first ready
  const active = new Map<string, number>(); // p/c -> active seconds (all of them)
  for (const e of evs) {
    if (e.ev === 'make') {
      requests.add(e.p);
      continue;
    }
    const k = `${e.p}/${e.c}`;
    if (e.ev === 'edit' && !firstReady.has(k)) edits.set(k, (edits.get(k) ?? 0) + 1);
    if (e.ev === 'active') active.set(k, (active.get(k) ?? 0) + e.s);
    if (e.ev === 'ready' && !firstReady.has(k)) {
      firstReady.set(k, e);
      if (!projectReady.has(e.p)) projectReady.set(e.p, e.t);
    }
  }
  const ready = [...firstReady.keys()];
  const waits = [...made].filter(([p]) => projectReady.has(p)).map(([p, t]) => projectReady.get(p)! - t);
  const makes = evs.filter((e) => e.ev === 'make').map((e) => e.t);
  const firstMake = makes.length ? makes[0] : null;
  const firstAfter = firstMake != null ? [...projectReady.values()].filter((t) => t >= firstMake) : [];
  const activeS = ready.reduce((s, k) => s + (active.get(k) ?? 0), 0);
  const nEdits = ready.map((k) => edits.get(k) ?? 0);
  let posted7 = 0;
  let posted7Of = 0;
  for (const [p, t] of made) {
    const out = posts.filter((x) => x.item === p && x.state === 'posted').map((x) => (x.posted_at ? Date.parse(x.posted_at) : NaN));
    const inTime = out.some((x) => Number.isFinite(x) && x - t <= 7 * DAY);
    if (inTime) posted7++;
    if (inTime || now - t >= 7 * DAY) posted7Of++;
  }
  return {
    made: requests.size,
    ready: ready.length,
    firstMin: firstMake != null && firstAfter.length ? minutes(Math.min(...firstAfter) - firstMake) : null,
    medianMin: waits.length ? minutes(median(waits)!) : null,
    activePerVideo: ready.length ? minutes((activeS * 1000) / ready.length) : null,
    asIs: nEdits.filter((n) => n === 0).length,
    editsPerVideo: nEdits.length ? Math.round((nEdits.reduce((a, b) => a + b, 0) / nEdits.length) * 10) / 10 : null,
    posted7,
    posted7Of,
    qcOverrides: [...firstReady.values()].filter((e) => e.qc === 1).length,
  };
}
