// Every change to a clip (a cut in the transcript, its cover, caption style or text, an effect) re-renders it in the
// background, so what goes out is what she sees: no 「重新导出」. Bursts coalesce (one render after the last change; a change
// while one runs = one more render after it, never a queue), and the progress is there to see.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { OutputDoc } from '../../../shared/v04';
import { useEngine } from './engine';

export type RenderPhase = 'idle' | 'waiting' | 'running' | 'done' | 'failed';
export interface RenderState {
  phase: RenderPhase;
  /** 0..1 over every target of the render */
  progress: number;
  error?: string;
  stage?: string;
  target?: string;
  targetIndex?: number;
  targets?: number;
  started?: number;
}

/** The clip's edit as it stands (every step, undone or not): when it changes, the clip is rendered again. */
export function editKey(d: Pick<OutputDoc, 'steps' | 'undo' | 'redo'>): string {
  return JSON.stringify([(d.steps ?? []).map((x) => [x.id, !!x.reverted]), d.undo ?? 0, d.redo ?? 0]);
}

/** Every target already has a final render of this edit: nothing to do. */
export function upToDate(d: Pick<OutputDoc, 'renders' | 'exports'>): boolean {
  const fresh = new Set((d.renders ?? []).filter((r) => r.fresh && (r.quality ?? 'final') === 'final').map((r) => r.target));
  return renderTargets(d).every((tg) => fresh.has(tg));
}

/** Preserve fresh exports, including an explicit watermark choice, when updating other versions. */
export function staleTargets(d: Pick<OutputDoc, 'renders' | 'exports'>): string[] {
  const fresh = new Set((d.renders ?? []).filter(r => r.fresh && (r.quality ?? 'final') === 'final').map(r => r.target));
  return renderTargets(d).filter(target => !fresh.has(target));
}

/** A change was made after the clip's newest final render and never rendered (an AI change applied while she was
 * away from the editor - the 77 s voice-over ask): opening the clip renders it. Older edits that were rendered stay. */
export function unrendered(d: Pick<OutputDoc, 'renders' | 'exports' | 'steps'>): boolean {
  if (upToDate(d)) return false;
  const steps = (d.steps ?? []).filter((x) => !x.reverted && x.at);
  if (!steps.length) return false;
  const last = steps.map((x) => String(x.at)).sort().pop()!;
  const made = (d.renders ?? []).filter((r) => (r.quality ?? 'final') === 'final' && r.at).map((r) => String(r.at)).sort().pop();
  return !made || last > made;
}

/** The render's targets: the clip itself and every version it has. */
export function renderTargets(d: Pick<OutputDoc, 'exports'>): string[] {
  return ['primary', ...new Set((d.exports ?? []).map((x) => x.target))];
}

export interface RenderEvent {
  job?: string;
  event?: string;
  target?: string;
  stage?: string;
  progress?: number;
  stage_progress?: number;
  error?: string;
}

const STAGES = ['canvas', 'timeline', 'audio', 'final'];

/** One background render at a time per clip: request() after a change (debounced), events in, state out. */
export class RenderQueue {
  private timer: ReturnType<typeof setTimeout> | null = null;
  private job: string | null = null;
  private starting = false;
  // A fast export can finish over SSE before the HTTP response supplies its job id.
  private earlyEnd = new Map<string, RenderEvent>();
  private again = false;
  private held = 0;
  private disposed = false;
  private generation = 0;
  private n = 1;
  private done = new Set<string>();
  private cur = 0;
  state: RenderState = { phase: 'idle', progress: 0 };

  constructor(
    private o: {
      start: (allowed: () => boolean) => Promise<{ job: string; targets: number } | null>;
      onState: (s: RenderState) => void;
      delay?: number;
      setTimer?: (f: () => void, ms: number) => ReturnType<typeof setTimeout>;
      clearTimer?: (t: ReturnType<typeof setTimeout>) => void;
    },
  ) {}

  private set(s: RenderState) {
    this.state = s;
    this.o.onState(s);
  }

  get busy(): boolean {
    return this.job != null || this.starting;
  }

  /** Another action renders every version itself (a recording's Finish): changes made meanwhile wait for it, and
   * then render only if they are not in that render (the start step finds the clip up to date and does nothing). */
  async hold<T>(p: Promise<T>): Promise<T> {
    this.held++;
    this.generation++;
    if (this.starting) this.again = true;
    if (this.timer) {
      (this.o.clearTimer ?? clearTimeout)(this.timer);
      this.timer = null;
      this.again = true;
      this.set({ phase: 'idle', progress: 0 });
    }
    try {
      return await p;
    } finally {
      this.held--;
      if (!this.held && this.again && !this.busy) {
        this.again = false;
        this.request();
      }
    }
  }

  /** a change: render after `delay` of quiet; while a render runs, once more after it */
  request() {
    if (this.disposed) return;
    if (this.held) {
      this.again = true;
      return;
    }
    if (this.busy) {
      this.again = true;
      return;
    }
    const clear = this.o.clearTimer ?? clearTimeout;
    const set = this.o.setTimer ?? setTimeout;
    if (this.timer) clear(this.timer);
    this.set({ phase: 'waiting', progress: 0 });
    this.timer = set(() => {
      this.timer = null;
      void this.run();
    }, this.o.delay ?? 1000);
  }

  private async run() {
    this.starting = true;
    this.again = false;
    this.done = new Set();
    this.cur = 0;
    this.set({ phase: 'running', progress: 0.02, started: Date.now() });
    try {
      const generation = this.generation;
      const r = await this.o.start(() => !this.held && !this.disposed && generation === this.generation);
      if (!r) return this.set({ phase: 'idle', progress: 0 });
      this.job = r.job;
      this.n = Math.max(1, r.targets);
      const end = this.earlyEnd.get(r.job);
      if (end) this.event(end);
    } catch (e) {
      this.set({ phase: 'failed', progress: 0, error: (e as Error).message });
    } finally {
      this.starting = false;
      this.earlyEnd.clear();
      if (this.again && !this.held && !this.job && !this.disposed) {
        this.again = false;
        this.request();
      }
    }
  }

  event(e: RenderEvent) {
    if (this.starting && !this.job && e.job && (e.event === 'render-done' || e.event === 'failed' || e.event === 'stopped')) {
      this.earlyEnd.set(e.job, e);
      return;
    }
    if (!this.job || e.job !== this.job) return;
    if (e.event === 'target-start') this.cur = 0.03;
    else if (e.event === 'stage-progress' && typeof e.stage_progress === 'number') this.cur = Math.max(this.cur, 0.75 + Math.min(1, Math.max(0, e.stage_progress)) * 0.24);
    else if (e.event === 'stage-done') this.cur = Math.max(this.cur, e.progress ?? (STAGES.indexOf(e.stage === 'frames' ? 'final' : e.stage ?? '') + 1) / STAGES.length);
    else if (e.event === 'target-done' && e.target) {
      this.done.add(e.target);
      this.cur = 0;
    }
    const end = e.event === 'render-done' || e.event === 'failed' || e.event === 'stopped';
    if (!end) return this.set({ phase: 'running', progress: Math.min(0.99, (this.done.size + this.cur) / this.n), stage: e.stage ?? (e.event === 'target-start' ? undefined : this.state.stage), target: e.target ?? this.state.target, targetIndex: Math.min(this.n, this.done.size + 1), targets: this.n, started: this.state.started });
    this.job = null;
    if (this.again) {
      this.again = false;
      return this.request();
    }
    this.set(e.event === 'render-done' ? { phase: 'done', progress: 1 } : e.event === 'failed' ? { phase: 'failed', progress: 0, error: e.error } : { phase: 'idle', progress: 0 });
  }

  activate() {
    this.disposed = false;
    if (this.state.phase === 'waiting') this.request();
  }

  dispose() {
    this.disposed = true;
    this.generation++;
    this.again = false;
    if (this.timer) (this.o.clearTimer ?? clearTimeout)(this.timer);
    this.timer = null;
  }
}

/** The clip re-renders by itself after a change (not on open: an older edit renders when she changes something). */
export function useAutoRender(item: string, clip: string, doc: OutputDoc | null, flush?: () => Promise<boolean>) {
  const { client, subscribe } = useEngine();
  const [state, setState] = useState<RenderState>({ phase: 'idle', progress: 0 });
  const docRef = useRef(doc);
  docRef.current = doc;
  const q = useMemo(
    () =>
      new RenderQueue({
        onState: setState,
        start: async (allowed) => {
          // Fetch after a manual render completes; the view may still show its earlier manifest.
          if (!client || !docRef.current || docRef.current.engine !== 'real' || docRef.current.caps.export === false) return null;
          if (flush && !(await flush())) return null;
          const d = await client.output(item, clip);
          const targets = staleTargets(d);
          if (!allowed() || !targets.length) return null;
          const r = await client.exportOutput(item, clip, targets);
          return { job: r.job, targets: targets.length };
        },
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [client, item, clip],
  );
  useEffect(() => { q.activate(); return () => q.dispose(); }, [q]);
  useEffect(() => subscribe((e) => (e.type === 'output-render' && e.item === item && e.clip === clip ? q.event(e as RenderEvent) : undefined)), [subscribe, item, clip, q]);
  const key = doc ? editKey(doc) : null;
  const seen = useRef<{ clip: string; key: string } | null>(null);
  useEffect(() => {
    if (!key) return;
    const id = `${item}/${clip}`;
    if (seen.current?.clip !== id) {
      seen.current = { clip: id, key }; // the clip as she opened it
      if (docRef.current && unrendered(docRef.current)) q.request(); // a change made while she was away: rendered now
      return;
    }
    if (seen.current.key === key) return;
    seen.current = { clip: id, key };
    q.request();
  }, [key, item, clip, q]);
  // "Updated" fades after a while
  useEffect(() => {
    if (state.phase !== 'done') return;
    const tm = window.setTimeout(() => setState((s) => (s.phase === 'done' ? { phase: 'idle', progress: 0 } : s)), 6000);
    return () => window.clearTimeout(tm);
  }, [state.phase]);
  const now = useCallback(() => q.request(), [q]);
  const hold = useCallback(<T,>(p: Promise<T>) => q.hold(p), [q]);
  return { state, now, hold };
}
