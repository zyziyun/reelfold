import { describe, expect, it } from 'vitest';
import { editKey, RenderQueue, renderTargets, staleTargets, unrendered, upToDate, type RenderState } from '../../src/renderer/src/lib/autoRender';

function harness() {
  const timers: (() => void)[] = [];
  const states: RenderState[] = [];
  let jobs = 0;
  const q = new RenderQueue({
    onState: (s) => states.push(s),
    start: async () => ({ job: `j${++jobs}`, targets: 2 }),
    setTimer: (f) => (timers.push(f), timers.length as unknown as ReturnType<typeof setTimeout>),
    clearTimer: (t) => (timers[(t as unknown as number) - 1] = () => undefined),
  });
  const fire = async () => {
    const f = timers.splice(0).pop();
    f?.();
    await Promise.resolve();
    await Promise.resolve();
  };
  return { q, states, fire, jobs: () => jobs, last: () => states[states.length - 1] };
}

describe('RenderQueue', () => {
  it('handles a completed export even when its event beats the start response', async () => {
    let fire!: () => void;
    const q = new RenderQueue({
      onState: () => undefined,
      start: async () => ({ job: 'fast', targets: 1 }),
      setTimer: (f, delay) => {
        expect(delay).toBe(1000);
        fire = f;
        return 1 as unknown as ReturnType<typeof setTimeout>;
      },
    });
    q.request();
    fire();
    q.event({ job: 'fast', event: 'render-done' });
    q.event({ job: 'unrelated', event: 'failed' });
    await Promise.resolve();
    expect(q.busy).toBe(false);
    expect(q.state.phase).toBe('done');
  });

  it('a burst of changes = one render after the quiet', async () => {
    const h = harness();
    h.q.request();
    h.q.request();
    h.q.request();
    expect(h.last().phase).toBe('waiting');
    await h.fire();
    expect(h.jobs()).toBe(1);
    expect(h.last().phase).toBe('running');
  });
  it('progress over every target, done at the end', async () => {
    const h = harness();
    h.q.request();
    await h.fire();
    h.q.event({ job: 'j1', event: 'target-start', target: 'primary' });
    h.q.event({ job: 'j1', event: 'stage-done', target: 'primary', stage: 'timeline', progress: 0.5 });
    expect(h.last().progress).toBeCloseTo(0.25);
    h.q.event({ job: 'j1', event: 'target-done', target: 'primary' });
    h.q.event({ job: 'other', event: 'render-done' }); // another clip's render is not ours
    expect(h.last().phase).toBe('running');
    h.q.event({ job: 'j1', event: 'target-done', target: 'douyin:vertical' });
    h.q.event({ job: 'j1', event: 'render-done' });
    expect(h.last()).toEqual({ phase: 'done', progress: 1 });
  });
  it('a change while it renders = exactly one more render after it', async () => {
    const h = harness();
    h.q.request();
    await h.fire();
    h.q.request();
    h.q.request();
    expect(h.jobs()).toBe(1);
    h.q.event({ job: 'j1', event: 'render-done' });
    expect(h.last().phase).toBe('waiting');
    await h.fire();
    expect(h.jobs()).toBe(2);
    h.q.event({ job: 'j2', event: 'render-done' });
    expect(h.last().phase).toBe('done');
  });
  it('Finish renders once: its own edit starts no background render while it runs, nor after it when up to date', async () => {
    const timers: (() => void)[] = [];
    const states: RenderState[] = [];
    let jobs = 0;
    let fresh = false; // the engine's renders after Finish: every version up to date
    const q = new RenderQueue({
      onState: (s) => states.push(s),
      start: async () => (fresh ? null : { job: `j${++jobs}`, targets: 2 }),
      setTimer: (f) => (timers.push(f), timers.length as unknown as ReturnType<typeof setTimeout>),
      clearTimer: (t) => (timers[(t as unknown as number) - 1] = () => undefined),
    });
    const fire = async () => {
      for (const f of timers.splice(0)) f();
      await Promise.resolve();
      await Promise.resolve();
    };
    q.request(); // the transcript's last cut, flushed just before Finish
    let done!: (v: string) => void;
    const finish = q.hold(new Promise<string>((r) => (done = r)));
    q.request(); // Finish's own edit (captions, the 9:16 version) reaches the editor while it renders
    await fire();
    expect(jobs).toBe(0);
    expect(states[states.length - 1].phase).toBe('idle'); // no "Updating the video" beside Finish
    fresh = true;
    done('ok');
    expect(await finish).toBe('ok');
    await fire(); // the held change is checked once: already in Finish's render, so nothing runs
    expect(jobs).toBe(0);
    expect(states[states.length - 1].phase).toBe('idle');
  });
  it('a change held by Finish that is not in its render still renders after it', async () => {
    const h = harness();
    let done!: () => void;
    const finish = h.q.hold(new Promise<void>((r) => (done = r)));
    h.q.request();
    await h.fire();
    expect(h.jobs()).toBe(0);
    done();
    await finish;
    await h.fire();
    expect(h.jobs()).toBe(1);
  });
  it('a failed render says so', async () => {
    const h = harness();
    h.q.request();
    await h.fire();
    h.q.event({ job: 'j1', event: 'failed', error: 'render exited 1' });
    expect(h.last()).toMatchObject({ phase: 'failed', error: 'render exited 1' });
  });
});

describe('what to render', () => {
  const doc = { steps: [{ id: 's1', reverted: false, describe: [] }], undo: 1, redo: 0, exports: [{ target: 'douyin:vertical' }], renders: [] as { target: string; fresh?: boolean; quality?: string; file: string }[] };
  it('every version of the clip', () => expect(renderTargets(doc)).toEqual(['primary', 'douyin:vertical']));
  it('any step (or undo) changes the edit key', () => {
    expect(editKey(doc)).not.toBe(editKey({ ...doc, undo: 0, redo: 1 }));
    expect(editKey(doc)).not.toBe(editKey({ ...doc, steps: [...doc.steps, { id: 's2', reverted: false, describe: [] }] }));
  });
  it('up to date only when every version has a fresh final render', () => {
    expect(upToDate(doc)).toBe(false);
    const r = [{ target: 'primary', fresh: true, file: 'a' }];
    expect(upToDate({ ...doc, renders: r })).toBe(false);
    expect(upToDate({ ...doc, renders: [...r, { target: 'douyin:vertical', fresh: true, quality: 'final', file: 'b' }] })).toBe(true);
    expect(upToDate({ ...doc, renders: [...r, { target: 'douyin:vertical', fresh: true, quality: 'preview', file: 'b' }] })).toBe(false);
  });
});

describe('unrendered', () => {
  const r = (at: string, fresh = false) => ({ target: 'primary', quality: 'final', file: 'x.mp4', fresh, at });
  const st = (id: string, at: string, reverted = false) => ({ id, at, describe: [], reverted });
  it('a change applied after the last render (the AI voice-over while she was away) renders on open', () => {
    expect(unrendered({ exports: [], renders: [r('2026-10-13T12:04:19')], steps: [st('s3', '2026-10-13T12:04:04'), st('s4', '2026-10-13T12:53:33')] })).toBe(true);
  });
  it('an edit that was rendered, a fresh render, or nothing changed: no render on open', () => {
    expect(unrendered({ exports: [], renders: [r('2026-10-13T12:04:19')], steps: [st('s3', '2026-10-13T12:04:04')] })).toBe(false);
    expect(unrendered({ exports: [], renders: [r('2026-10-13T12:04:19', true)], steps: [st('s4', '2026-10-13T12:53:33')] })).toBe(false);
    expect(unrendered({ exports: [], renders: [], steps: [] })).toBe(false);
    expect(unrendered({ exports: [], renders: [r('2026-10-13T12:04:19')], steps: [st('s4', '2026-10-13T12:53:33', true)] })).toBe(false);
  });
});

it('reports the active stage, version number and real frame progress without moving backward', async () => {
 const h = harness(); h.q.request(); await h.fire();
 h.q.event({job:'j1', event:'target-start', target:'primary'});
 h.q.event({job:'j1', event:'stage-start', target:'primary', stage:'audio'});
 expect(h.last()).toMatchObject({stage:'audio', target:'primary', targetIndex:1, targets:2});
 h.q.event({job:'j1', event:'stage-progress', target:'primary', stage:'frames', stage_progress:0.5});
 expect(h.last().progress).toBeCloseTo(0.435);
 h.q.event({job:'j1', event:'stage-done', target:'primary', stage:'cover'});
 expect(h.last().progress).toBeCloseTo(0.435);
 h.q.event({job:'j1', event:'target-done', target:'primary'});
 h.q.event({job:'j1', event:'target-start', target:'xiaohongshu:vertical'});
 expect(h.last()).toMatchObject({targetIndex:2, targets:2});
});


it('updates only stale targets and preserves a fresh explicit export', () => {
  expect(staleTargets({ exports: [{ target: 'tiktok:vertical' }], renders: [
    { target: 'primary', file: 'clean.mp4', fresh: true, quality: 'final' },
    { target: 'tiktok:vertical', file: 'old.mp4', fresh: false, quality: 'final' },
  ] })).toEqual(['tiktok:vertical']);
});

it('a manual export blocks a pending background start and disposal cannot restart it', async () => {
  const timers: (() => void)[] = [];
  let enter!: () => void;
  const reading = new Promise<void>(resolve => { enter = resolve; });
  let exported = 0;
  const q = new RenderQueue({
    onState: () => {},
    setTimer: fn => (timers.push(fn), timers.length as unknown as ReturnType<typeof setTimeout>),
    clearTimer: () => {},
    start: async allowed => { await reading; if (!allowed()) return null; exported++; return { job: 'auto', targets: 1 }; },
  });
  q.request(); timers.shift()!();
  let finish!: () => void;
  const held = q.hold(new Promise<void>(resolve => { finish = resolve; }));
  enter(); await Promise.resolve(); await Promise.resolve();
  expect(exported).toBe(0);
  q.dispose(); finish(); await held;
  expect(timers).toHaveLength(0);
  expect(exported).toBe(0);
});


it('replays a waiting render after a Strict Mode effect remount', async () => {
  const h = harness();
  h.q.request(); h.q.dispose(); h.q.activate();
  await h.fire();
  expect(h.jobs()).toBe(1);
});


it('discards a stale background read even if the manual export finishes before that read returns', async () => {
  const timers: (() => void)[] = [];
  let read!: () => void;
  const reading = new Promise<void>(resolve => { read = resolve; });
  let fresh = false, exported = 0;
  const q = new RenderQueue({
    onState: () => {},
    setTimer: fn => (timers.push(fn), timers.length as unknown as ReturnType<typeof setTimeout>),
    clearTimer: () => {},
    start: async allowed => { const wasFresh = fresh; await reading; if (!allowed() || wasFresh) return null; exported++; return { job: 'auto', targets: 1 }; },
  });
  q.request(); timers.shift()!();
  await q.hold(Promise.resolve());
  fresh = true; read();
  for (let i = 0; i < 8; i++) await Promise.resolve();
  expect(exported).toBe(0);
  expect(timers).toHaveLength(1);
  timers.shift()!();
  for (let i = 0; i < 8; i++) await Promise.resolve();
  expect(exported).toBe(0);
});
