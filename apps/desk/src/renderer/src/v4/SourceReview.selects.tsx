import { useState, useSyncExternalStore } from 'react';
import { resolveSpan, validSpan, type ReviewBatch, type ReviewHit } from '../../../shared/sourceReview';
import { fmtClock, t } from '../i18n';
import { useEngine } from '../lib/engine';
import { errText } from './msg';

const id = (h: ReviewHit) => [h.batch,h.row,h.index,h.stamp,h.transcript,h.start,h.end].join(':');
type Progress = { running?: boolean; directory?: string; done: Record<string,string[]>; errors: Record<string,string> };
const exporting = () => [...jobs.values()].some(j => j.running);
export function sourceLabel(batches: ReviewBatch[], h: ReviewHit) {
  const b = batches.find(b => b.id === h.batch)!;
  const index = b.rows.findIndex(r => r.id === h.row);
  const title = b.title || t('sr.batchNo', { n: batches.length - batches.indexOf(b) });
  return title + ' · #' + (index+1) + ' · ' + b.rows[index].versions[0].path.split(/[\\/]/).pop();
}
// A folder picker or export can outlive its shelf, e.g. when moving to the next clip.
const jobs = new Map<string, Progress>();
const updates = new EventTarget();
function subscribe(cb: () => void) {
  updates.addEventListener('change', cb);
  return () => updates.removeEventListener('change', cb);
}
function report(key: string, value?: Progress) {
  if (value) jobs.set(key, value);
  else jobs.delete(key);
  updates.dispatchEvent(new Event('change'));
}

export function useSelects(batch: string, batches: ReviewBatch[], locked: boolean,
  preview: (hit: ReviewHit, sequence?: number) => void) {
  const { client } = useEngine();
  const key = 'sr-selects-' + batch;
  const [saved, setSaved] = useState<ReviewHit[]>(() => {
    try {
      const stored = JSON.parse(localStorage.getItem(key) ?? '[]');
      return stored.filter((h: ReviewHit) => h && typeof h.text === 'string' && typeof h.stamp === 'string'
        && Number.isFinite(h.start) && Number.isFinite(h.end));
    } catch { return []; }
  });
  const [warning, warn] = useState('');
  const job = useSyncExternalStore(subscribe, () => jobs.get(key));
  const pending = job?.running;
  const busy = useSyncExternalStore(subscribe, exporting);
  const failed = job && Object.keys(job.errors).length;
  function save(next: ReviewHit[]) {
    if (jobs.get(key)?.running) return;
    try {
      if (next.length) localStorage.setItem(key, JSON.stringify(next));
      else localStorage.removeItem(key);
      setSaved(next);
      if (job && next.length) {
        const ids = new Set(next.map(id));
        const retained = <T,>(entries: Record<string,T>) =>
          Object.fromEntries(Object.entries(entries).filter(([k]) => ids.has(k)));
        report(key, { directory: job.directory, done: retained(job.done), errors: retained(job.errors) });
      } else report(key);
      warn('');
    } catch { warn(t('sr.notSaved')); }
  }
  async function write() {
    if (!client || exporting()) return;
    const remaining = saved.filter(h => !job?.done[id(h)]);
    const queue = remaining.length ? remaining : saved;
    const done: Progress['done'] = remaining.length ? { ...job?.done } : {};
    const errors: Record<string,string> = {};
    report(key, { running:true, done:{...done}, errors:{} });
    try {
      const directory = await window.desk.exportFolder(job?.directory);
      if (!directory) return report(key, job);
      for (const h of queue) {
        try {
          done[id(h)] = (await client.exportReviewRange(h, directory)).files;
        } catch (e) { errors[id(h)] = errText(e); }
        report(key, { running:true, done:{...done}, errors:{...errors} });
      }
      report(key, { directory, done, errors });
    } catch (e) {
      warn(errText(e));
      report(key, job);
    }
  }
  const sources = saved.map(h => resolveSpan(batches, h));
  const stale = saved.some((h,i) => !sources[i] || !validSpan(sources[i]!,h));
  function keep(h: ReviewHit) {
    const included = saved.some(s => id(s) === id(h));
    return <button className="btn sm" data-testid="sr-keep-select" disabled={pending || included || locked}
      onClick={() => save([...saved,h])}>{t(included ? 'sr.queuedRange' : 'sr.keepSelect')}</button>;
  }
  const list = saved.length > 0 && <details className="sr-selects" data-testid="sr-selects" open>
    <summary>{t('sr.selects')} · {saved.length}</summary>
    <div className="sr-choices">
      <button data-testid="sr-listen-selects" disabled={locked || stale} onClick={() => preview(saved[0],0)}>{t('sr.playRanges')}</button>
      <button data-testid="sr-export-selects" disabled={locked || busy || !client || stale}
        onClick={() => void write()}>{t(failed ? 'sr.retrySelects' : 'sr.exportSelects')}</button>
    </div>
    {job && <small role="status">{t('sr.savedFiles', { n: Object.values(job.done).flat().length })} · {Object.keys(job.done).length}/{saved.length}</small>}
    {saved.map((h,i) => {
      const v = sources[i];
      return <div key={id(h)} className="sr-select">
        <button className="sr-result" disabled={!v || locked} onClick={() => preview(h)}>
          <small>{v ? sourceLabel(batches,h) : t('sr.sourceGone')} · {fmtClock(h.start,true)} – {fmtClock(h.end,true)}</small>
          {h.text}
          {job?.done[id(h)]?.map(path => <small key={path}>{path}</small>)}
          {job?.errors[id(h)] && <small role="alert">{job.errors[id(h)]}</small>}
        </button>
        <button className="sr-hint" disabled={pending} aria-label={t('sr.dropRange')}
          onClick={() => save(saved.filter(s => s !== h))}>×</button>
      </div>;
    })}
  </details>;
  return { saved, warning, keep, list };
}
