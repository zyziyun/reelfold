import { useEffect, useMemo, useRef, useState } from 'react';
import { findReviewLines, resolveSpan, selectedVersion, validSpan, type ReviewBatch, type ReviewHit,
  type ReviewLine, type ReviewRow, type ReviewSpan, type ReviewVersion, type SourceNote } from '../../../shared/sourceReview';
import { fmtClock, t } from '../i18n';
import { useEngine } from '../lib/engine';
import { sourceLabel, useSelects } from './SourceReview.selects';
import { media } from './kit';

export const spanType = 'application/x-reelfold-review-range';
export type FoundVideo = ReviewVersion & { span?: ReviewSpan };
export type SearchState = {
  open?: boolean; scope?: string[]; query?: string; hit?: ReviewHit;
};
export type FindProps = {
  session: SearchState;
  batches: ReviewBatch[];
  batch: string;
  notes: SourceNote[];
  enabled: boolean;
  locked: boolean;
  onAdd: (v: FoundVideo, note?: SourceNote) => void;
  onListen: () => void;
};

function useLines(keys: string, attempt: number) {
  const { client } = useEngine();
  const cache = useRef(new Map<string, ReviewLine[]>());
  const [lines, setLines] = useState(new Map<string, ReviewLine[]>());
  useEffect(() => {
    if (!client || !keys) return;
    let active = true;
    const loaded = new Map(cache.current);
    setLines(loaded);
    const queue = keys.split(',').filter(k => !cache.current.has(k));
    async function read() {
      while (active && queue.length) {
        const key = queue.shift()!;
        const result = await client!.reviewTranscript(key).catch(() => []);
        if (!active) return;
        if (result.length) cache.current.set(key, result);
        loaded.set(key, result);
        if (queue.length % 12 === 0) setLines(new Map(loaded));
      }
    }
    for (let i = 0; i < 3; i++) void read();
    return () => { active = false; };
  }, [client, keys, attempt]);
  return lines;
}

const basename = (path: string) => path.split(/[\\/]/).pop();
const clock = (s: ReviewSpan) => fmtClock(s.start, true) + ' – ' + fmtClock(s.end, true);

export function FindClips(props: FindProps) {
  const { batches, batch, session } = props;
  const [attempt, retry] = useState(0);
  const [scope, include] = useState(session.scope ?? [batch]);
  const [query, search] = useState(session.query ?? '');
  const [limit, show] = useState(30);
  const [hit, choose] = useState(session.hit);
  const [auto, autoplay] = useState(false);
  const [sequence, run] = useState<number>();
  function preview(h?: ReviewHit, index?: number) {
    autoplay(true);
    choose(h);
    run(index);
  }
  const selects = useSelects(batch, batches, props.locked, preview);
  function advance() {
    if (sequence == null) return;
    const next = selects.saved[sequence+1];
    preview(next, next ? sequence+1 : undefined);
  }
  useEffect(() => { Object.assign(session, { query, hit, scope }); }, [session, query, hit, scope]);
  const sources = useMemo(() => batches.filter(b => scope.includes(b.id)).flatMap(b =>
    b.rows.filter(r => r.state !== 'rejected' && !selectedVersion(r).discarded && selectedVersion(r).kind !== 'photo')
      .map(row => ({ batch: b.id, row, report: selectedVersion(row).scan?.analysis }))), [batches, scope]);
  const lines = useLines([...new Set(sources.map(s => s.report?.transcript).filter(Boolean))].join(','), attempt);
  const { gaps, hits } = useMemo(() => {
    const gaps: { row: ReviewRow; reason: string }[] = [];
    const hits = sources.flatMap(({ batch, row, report }) => {
      const key = report?.transcript;
      const transcript = key ? lines.get(key) : undefined;
      if (!transcript?.length) {
        const scan = selectedVersion(row).scan;
        const reason = key && !transcript ? t('sr.checking') : report && report.asr !== 'ready'
          ? t(('sr.text_' + report.asr) as `sr.text_${typeof report.asr}`) : key || scan?.state === 'failed' ? t('sr.failed') : t('sr.unscanned');
        gaps.push({ row, reason });
      }
      return query.trim() ? findReviewLines(batch, row, transcript ?? [], query) : [];
    });
    return { gaps, hits };
  }, [sources, lines, query]);
  const label = (b: ReviewBatch) => b.title || basename(b.rows[0].versions[0].path);
  const source = hit && resolveSpan(batches, hit);
  return <div className="sr-find" onKeyDown={e => e.stopPropagation()}>
    {selects.warning && <small role="alert">{selects.warning}</small>}
    {hit ? <>
      <button className="sr-hint" data-testid="sr-back-find" onClick={() => preview()}>‹ {sequence == null
        ? t('sr.find') + ' · ' + query : t('sr.exitRanges') + ' · ' + (sequence+1) + '/' + selects.saved.length}</button>
      {source ? <RangePreview {...props} key={sequence ?? 'single'} item={source} hit={hit} auto={auto}
        keep={selects.keep} end={sequence == null ? undefined : advance} change={choose} lines={lines.get(hit.transcript ?? '') ?? []} />
        : <p role="alert">{t('sr.sourceGone')}</p>}
    </> : <>
      <input type="search" autoFocus aria-label={t('sr.findPrompt')} placeholder={t('sr.findPrompt')}
        value={query} onChange={e => { search(e.target.value); show(30); }} />
      {selects.list}
      {batches.length > 1 && <details>
        <summary>{t('sr.batch')} · {scope.length}</summary>
        {batches.map((b, i) => <label key={b.id}><input type="checkbox" checked={scope.includes(b.id)}
          disabled={b.id === batch} onChange={e => include(e.target.checked ? [...scope,b.id] : scope.filter(id => id !== b.id))} />
          {batches.length-i} · {label(b)}</label>)}
      </details>}
      <details>
        <summary>{t('sr.coverage', { n: (sources.length-gaps.length) + '/' + sources.length })}</summary>
        {sources.some(s => s.report?.transcript && lines.get(s.report.transcript)?.length === 0) &&
          <button className="sr-hint" onClick={() => retry(attempt+1)}>{t('sr.tryScan')}</button>}
        {gaps.map(({ row, reason }) => <small key={row.id}>{basename(selectedVersion(row).path)} · {reason}</small>)}
      </details>
      {query.trim() && !hits.length && !gaps.some(g => g.reason === t('sr.checking')) && <small>{t('sr.emptyFind')}</small>}
      {hits.slice(0,limit).map((h,i) => {
        return <button className="sr-result" data-testid="sr-hit" key={i} onClick={() => preview(h)}>
          <small>{t(`sr.${h.kind}`)} · {clock(h)}</small>
          {h.text}
          <small>{sourceLabel(batches,h)} · {h.index ? t('sr.round', { n: h.index }) : t('sr.original')}</small>
        </button>;
      })}
      {hits.length > limit && <button className="sr-hint" onClick={() => show(limit+30)}>{t('sr.moreHits')}</button>}
    </>}
  </div>;
}

function RangePreview({ batches, item, hit, auto, change, keep, end, lines, onListen, enabled, locked, notes, onAdd }: FindProps & {
  keep: ReturnType<typeof useSelects>['keep']; item: ReviewVersion; hit: ReviewHit; auto: boolean; end?: () => void; change: (range: ReviewHit) => void; lines: ReviewLine[];
}) {
  const video = useRef<HTMLVideoElement>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const range = hit;
  const [target, select] = useState('');
  const [error, fail] = useState(false);
  const [playing, play] = useState(false);
  const valid = validSpan(item, range) && !error;
  const before = lines.findLast(l => l.start < range.start - .0001);
  const after = lines.find(l => l.end > range.end + .0001);
  const note = notes.find(n => n.id === target);
  const allowed = enabled && !locked && valid && (!target || note);
  function listen() {
    const v = video.current!;
    if (!valid || locked) return;
    onListen();
    v.currentTime = range.start;
    void v.play().catch(() => play(false));
  }
  useEffect(() => {
    if (locked || error) video.current?.pause();
    if (!playing) return;
    const v = video.current!;
    const timer = window.setInterval(() => {
      if (!v.paused && v.currentTime >= range.end) { v.pause(); end?.(); }
    }, 16);
    const stop = (e: Event) => { if (e.target !== v && e.target !== audio.current) v.pause(); };
    const desk = v.closest('.sr-layout');
    desk?.addEventListener('play', stop, true);
    return () => { window.clearInterval(timer); desk?.removeEventListener('play', stop, true); };
  }, [playing, range.end, locked, error, end]);
  function adjust(next: Partial<ReviewSpan>) {
    video.current?.pause();
    change({ ...range, ...next });
  }
  return <>
    <video ref={video} data-testid="sr-audition" onEnded={end} src={media(item.path,item.stamp)} onLoadedMetadata={e => {
        if (auto) listen();
        else if (valid) e.currentTarget.currentTime = range.start;
      }}
      onError={() => fail(true)} muted={!!item.track} onPlaying={e => {
        play(true);
        if (audio.current) {
          audio.current.currentTime = e.currentTarget.currentTime;
          void audio.current.play().catch(e => { if (e.name !== 'AbortError') fail(true); });
        }
      }} onWaiting={() => audio.current?.pause()} onPause={() => { audio.current?.pause(); play(false); }} />
    {item.track && <audio ref={audio} src={media(item.track.path,item.track.stamp)} onError={() => fail(true)} />}
    <small>{sourceLabel(batches,hit)} · {clock(range)}</small>
    {error && <small role="alert">{t('sr.sourceGone')}</small>}
    <div className="sr-choices">
      <button disabled={!valid || locked} onClick={() => playing ? video.current?.pause() : listen()}>{t(playing ? 'sr.pauseHere' : 'sr.startPlay')}</button>
      {!end && !!lines.length && <>
        <button disabled={!before} onClick={() => adjust({ start: Math.max(0,before!.start) })}>{t('sr.expandLeft')}</button>
        <button disabled={!after} onClick={() => adjust({ end: Math.min(item.duration,after!.end) })}>{t('sr.expandRight')}</button>
      </>}
    </div>
    <small>{hit.text}</small>
    {!end && <>
    <div className="sr-bounds">{(['start','end'] as const).map(k =>
      <label key={k}>{t(`sr.${k}`)}<input type="number" step=".05" min="0" max={item.duration}
        data-testid={'sr-find-'+k} value={Number.isFinite(range[k]) ? range[k] : ''}
        onChange={e => adjust({ [k]: e.target.valueAsNumber })} /></label>)}</div>
    {enabled && notes.length > 0 && <select aria-label={t('sr.attachSpan')} value={target} onChange={e => select(e.target.value)}>
        <option value="">{t('sr.addHere')}</option>
        {notes.filter(n => !n.voice && !n.proposal && (n.op === 'ai' || n.op === 'insert')).map(n =>
          <option value={n.id} key={n.id}>{fmtClock(n.at,true)} · {n.text || basename(n.clip?.path ?? '')}</option>)}
      </select>}
    <div className="sr-span-actions">
      {valid && keep(hit)}
      {enabled && <button className="btn sm" data-testid="sr-attach-span" disabled={!allowed} draggable={!!allowed}
        onDragStart={e => { e.dataTransfer.effectAllowed = 'copy'; e.dataTransfer.setData(spanType, JSON.stringify(range)); }}
        onClick={() => { video.current?.pause(); onAdd({ ...item, span: range }, note); }}>{t('sr.attachSpan')}</button>}
    </div>
    </>}
  </>;
}
