import { useEffect, useRef, useState, type RefObject } from 'react';
import { fmtClock, t } from '../i18n';

type Range = { start: number; end: number; verdict?: 'keep' | 'skip' };
function stamp(seconds: number) {
  const ms = Math.round(seconds * 1000);
  const fraction = String(ms % 1000).padStart(3, '0').replace(/0+$/, '');
  return fmtClock(Math.floor(ms / 1000)) + (fraction ? '.' + fraction : '');
}
const label = (r: Range) => stamp(r.start) + '–' + stamp(r.end);
const same = (a: Range, b: Range) => a.start === b.start && a.end === b.end;

// A shortlist belongs to one source version. It never writes to the edit queue.
export function useCandidates(video: RefObject<HTMLVideoElement | null>, key: string, duration: number, locked: boolean, legacyKey: string) {
  const valid = (r: Range) => r && Number.isFinite(r.start) && r.start >= 0 && Number.isFinite(r.end) && r.end <= duration && r.end > r.start;
  const [ranges, setRanges] = useState<Range[]>(() => {
    try {
      const raw = localStorage.getItem(key) ?? sessionStorage.getItem(legacyKey);
      return (JSON.parse(raw ?? '[]') as Range[]).filter(valid);
    } catch { return []; }
  });
  const [notSaved, warn] = useState(false);
  const [keptOnly, filter] = useState(false);
  const kept = ranges.flatMap((r,i) => r.verdict === 'keep' ? [i] : []);
  const [cycle, restart] = useState(0);
  const [index, select] = useState(0);
  const [running, run] = useState(false);
  const [finished, finish] = useState(false);
  const active = ranges[index];
  const sequence = useRef(0);
  const selected = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    selected.current?.scrollIntoView({block: 'nearest', inline: 'nearest'});
  }, [index, ranges.length]);
  useEffect(() => {
    try {
      if (ranges.length) localStorage.setItem(key, JSON.stringify(ranges));
      else localStorage.removeItem(key);
      sessionStorage.removeItem(legacyKey);
      warn(false);
    } catch { warn(true); }
  }, [ranges, key, legacyKey]);

  function stop() {
    sequence.current++;
    if (running) video.current?.pause();
    run(false);
  }
  function previous() {
    play(keptOnly ? kept[Math.max(0, kept.indexOf(index) - 1)] : Math.max(0, index - 1));
  }
  function play(start: number, only = keptOnly) {
    const v = video.current;
    if (!v || locked || !ranges.length) return;
    const token = ++sequence.current;
    const i = only ? kept.find(k => k >= start) ?? ranges.length : start;
    filter(only);
    if (i >= ranges.length) {
      v.pause();
      // The out point belongs to the next range.
      v.currentTime = Math.max(active.start, active.end - .001);
      finish(true);
      run(false);
      return;
    }
    finish(false);
    select(i);
    restart(token);
    v.currentTime = ranges[i].start;
    run(true);
    void v.play().catch(() => { if (sequence.current === token) run(false); });
  }
  function decide(verdict: Range['verdict']) {
    setRanges(ranges.map((r, i) => i === index ? { ...r, verdict } : r));
    play(index + 1);
  }
  const go = useRef(play);
  go.current = play;
  useEffect(() => {
    const v = video.current;
    if (!v || !running || !active) return;
    if (locked) { v.pause(); run(false); return; }
    const token = sequence.current;
    let timer: number;
    let done = false;
    let last = v.currentTime;
    let updated = performance.now();
    let retries = 0;
    const check = () => {
      clearTimeout(timer);
      if (done || token !== sequence.current || v.seeking) return;
      if (v.ended || v.currentTime >= active.end - .002) {
        done = true;
        go.current(index + 1);
      } else if (!v.paused) {
        // Chromium can remain in HAVE_CURRENT_DATA after rapid seeks and a
        // rate change. Re-prime the decoder at the stalled position only.
        const now = performance.now();
        if (v.currentTime !== last || v.readyState >= 3) {
          last = v.currentTime;
          updated = now;
        } else if (now - updated > 650) {
          if (++retries > 2) {
            v.pause();
            run(false);
            return;
          }
          updated = now;
          v.currentTime = last;
        }
        const remaining = (active.end - v.currentTime) * 1000 / v.playbackRate;
        timer = window.setTimeout(check, v.readyState < 3 ? 60 : Math.min(60, Math.max(1, remaining - 4)));
      } else {
        updated = performance.now();
      }
    };
    const scrub = () => {
      if (done || token !== sequence.current) return;
      if (v.currentTime < active.start - .002 || v.currentTime > active.end + .002) {
        done = true;
        run(false);
      }
    };
    const events = ['playing', 'pause', 'ratechange', 'seeked', 'ended', 'timeupdate'];
    for (const event of events) v.addEventListener(event, check);
    v.addEventListener('seeking', scrub);
    check();
    return () => {
      done = true;
      clearTimeout(timer);
      for (const event of events) v.removeEventListener(event, check);
      v.removeEventListener('seeking', scrub);
    };
  }, [active, index, running, video, locked, cycle]);

  useEffect(() => {
    if (!running || locked) return;
    const keys = (e: KeyboardEvent) => {
      if (e.altKey || e.ctrlKey || e.metaKey || e.isComposing || e.repeat ||
        (e.target instanceof Element && e.target.closest('input, textarea, select, [contenteditable=true], dialog'))) return;
      switch (e.key.toLowerCase()) {
        case 'p': previous(); break;
        case 'k': decide('keep'); break;
        case 's': decide('skip'); break;
        case 'escape': stop(); break;
        default: return;
      }
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener('keydown', keys, true);
    return () => window.removeEventListener('keydown', keys, true);
  });
  function add(start?: number, end?: number, after?: () => void) {
    if (start == null || end == null || !valid({ start, end })) return null;
    const range = { start, end };
    const found = ranges.findIndex(r => same(r, range));
    return <button className="btn sm" data-testid="sr-candidate" disabled={locked || found >= 0}
      onClick={() => {
        stop();
        finish(false);
        const next = [...ranges, range].sort((a,b) => a.start-b.start);
        setRanges(next);
        select(next.indexOf(range));
        after?.();
      }}>{t(found >= 0 ? 'sr.queuedRange' : 'sr.addRange')}</button>;
  }
  const controls = active && <div className="sr-shortlist" data-testid="sr-shortlist">
    {notSaved && <small role="alert">{t('sr.notSaved')}</small>}
    <div className="sr-line">
      <button className="btn sm" disabled={locked} data-testid="sr-play-ranges" onClick={() => running ? stop() : play(0, false)}>
        {t(running ? 'sr.exitRanges' : 'sr.playRanges')} · {running && keptOnly
          ? (kept.indexOf(index)+1)+'/'+kept.length
          : (running ? (index+1)+'/' : '')+ranges.length}
      </button>
      {running ? <>
        <button className="btn sm ghost" onClick={previous}>{t('sr.prevRange')} <kbd>P</kbd></button>
        <button className="btn sm" onClick={() => decide('keep')}>{t('sr.keepRange')} <kbd>K</kbd></button>
        <button className="btn sm ghost" onClick={() => decide('skip')}>{t('sr.skipRange')} <kbd>S</kbd></button>
      </> : <>
        <button className="btn sm" data-testid="sr-play-kept" disabled={locked || !kept.length} onClick={() => play(0, true)}>
          {t('sr.playKept')} · {kept.length}
        </button>
        <small className="muted">{t(finished ? 'sr.rangesDone' : 'sr.rangesHint')}</small>
        <button className="btn ghost sm" onClick={() => {setRanges(ranges.filter((_,i) => i !== index)); select(0); finish(false);}}>
          {t('sr.dropRange')}
        </button>
      </>}
    </div>
    <div className="sr-range-list">
      {ranges.map((r,i) => <button key={label(r)+i} ref={i === index ? selected : undefined} className="btn sm" aria-pressed={i===index}
        disabled={locked} data-verdict={r.verdict} onClick={() => play(i, false)}>
        {r.verdict === 'keep' ? '✓ ' : r.verdict === 'skip' ? '– ' : ''}{label(r)}
      </button>)}
    </div>
  </div>;
  return { add, controls, stop, running };
}
