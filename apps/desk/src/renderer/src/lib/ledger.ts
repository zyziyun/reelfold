// The renderer's side of the local value ledger (shared/ledger.ts, kept by main in <userData>/ledger.jsonl, never
// sent anywhere). Most events are recorded where the engine client is made (withLedger): Make it (startIntake),
// an edit (editOutput), scheduling (schedule / scheduleMany / scheduleClips) and approvals in a review
// (applyReview). The editor adds an export from its export card (ledgerReady) and her active time (useActiveTime).
import { useEffect, useRef } from 'react';
import type { EngineClient } from '../../../shared/engineClient';
import { clipKey, ACTIVE_MAX_S, type LedgerEvent, type ReadyVia } from '../../../shared/ledger';

const PROJECT = /^[0-9a-f]{12}$/;

function add(e: LedgerEvent) {
  try {
    void window.desk.ledger?.add(e).catch(() => undefined);
  } catch {
    /* no bridge (unit tests) */
  }
}

/** Clips already marked postable in this window: the first time is what counts, later ones are not sent again. */
const readyOnce = new Set<string>();

/** A clip judged postable: `qc` is read from the project's clip list (red / yellow = flagged, shipped anyway). */
export async function ledgerReady(client: EngineClient, item: string, clip: string, via: ReadyVia) {
  if (!PROJECT.test(item) || !clip) return;
  const k = `${item}/${clip}`;
  if (readyOnce.has(k)) return;
  readyOnce.add(k);
  let qc: 0 | 1 = 0;
  try {
    const q = (await client.clips(item)).clips.find((c) => c.id === clip)?.qc;
    qc = q === 'red' || q === 'yellow' ? 1 : 0;
  } catch {
    /* an older project without a clip list: not flagged */
  }
  add({ ev: 'ready', t: Date.now(), p: item, c: clipKey(clip), via, qc });
}

function readyMany(client: EngineClient, rows: { item: string; clip: string }[], via: ReadyVia) {
  for (const r of rows) void ledgerReady(client, r.item, r.clip, via);
}

/** The engine client with the ledger's hooks (the calls behave exactly as before; recording never throws). */
export function withLedger(c: EngineClient): EngineClient {
  const intake = c.startIntake.bind(c);
  c.startIntake = async (...a: Parameters<EngineClient['startIntake']>) => {
    const r = await intake(...a);
    const opts = a[4] as { sampleName?: string } | undefined;
    // the sample is a tour, not her video; a goal is a group (its videos are projects of their own)
    if (r && !r.goal && !opts?.sampleName && PROJECT.test(r.id)) add({ ev: 'make', t: Date.now(), p: r.id });
    return r;
  };
  const edit = c.editOutput.bind(c);
  c.editOutput = async (...a: Parameters<EngineClient['editOutput']>) => {
    const r = await edit(...a);
    // adding an export size on the way out is not a change to the video
    const real = a[2].some((o) => o.op !== 'export_add');
    if (real && PROJECT.test(a[0])) add({ ev: 'edit', t: Date.now(), p: a[0], c: clipKey(a[1]) });
    return r;
  };
  const one = c.schedule.bind(c);
  c.schedule = async (...a: Parameters<EngineClient['schedule']>) => {
    const r = await one(...a);
    readyMany(c, [a[0]], 'schedule');
    return r;
  };
  const many = c.scheduleMany.bind(c);
  c.scheduleMany = async (...a: Parameters<EngineClient['scheduleMany']>) => {
    const r = await many(...a);
    readyMany(c, a[0], 'schedule');
    return r;
  };
  const clips = c.scheduleClips.bind(c);
  c.scheduleClips = async (...a: Parameters<EngineClient['scheduleClips']>) => {
    const r = await clips(...a);
    readyMany(c, a[0].clips, 'schedule');
    return r;
  };
  const review = c.applyReview.bind(c);
  c.applyReview = async (...a: Parameters<EngineClient['applyReview']>) => {
    const r = await review(...a);
    readyMany(c, (r?.approved ?? []).map((clip) => ({ item: a[0], clip })), 'approve');
    return r;
  };
  return c;
}

/** Seconds of input (keys, pointer, wheel) in the last minute count as active while the window is shown. */
const IDLE_MS = 60000;
const FLUSH_MS = 30000;

/** Her active time on one clip in the editor, sent every 30 s and when she leaves it. */
export function useActiveTime(item: string, clip: string) {
  const acc = useRef(0);
  useEffect(() => {
    if (!PROJECT.test(item) || !clip) return;
    let last = Date.now();
    let tick = Date.now();
    const poke = () => {
      last = Date.now();
    };
    const flush = () => {
      const s = Math.round(acc.current);
      acc.current = 0;
      if (s > 0) add({ ev: 'active', t: Date.now(), p: item, c: clipKey(clip), s: Math.min(s, ACTIVE_MAX_S) });
    };
    const ev = ['keydown', 'pointerdown', 'pointermove', 'wheel'] as const;
    for (const k of ev) window.addEventListener(k, poke, { passive: true });
    const tm = window.setInterval(() => {
      const now = Date.now();
      if (document.visibilityState === 'visible' && now - last < IDLE_MS) acc.current += Math.min(now - tick, 2000) / 1000;
      tick = now;
    }, 1000);
    const fl = window.setInterval(flush, FLUSH_MS);
    return () => {
      for (const k of ev) window.removeEventListener(k, poke);
      window.clearInterval(tm);
      window.clearInterval(fl);
      flush();
    };
  }, [item, clip]);
}
