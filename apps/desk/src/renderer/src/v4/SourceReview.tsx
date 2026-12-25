import { useEffect, useRef, useState } from 'react';
import { ArrowRight, Check, ChevronLeft, ChevronRight, Film, Pencil, Plus, Trash2 } from 'lucide-react';
import { asksForInsert } from '../../../shared/sourceReview';
import type { ReviewData, ReviewRow, ReviewVersion, SourceEdit, SourceNote, EditOp } from '../../../shared/sourceReview';
import { IS_LITE } from '../../../shared/edition';
import { useCreateEnabled } from '../create/flag';
import { VoiceNote } from '../create/learning/VoiceNote';
import { fmtClock, t } from '../i18n';
import { useEngine } from '../lib/engine';
import { go } from '../lib/router';
import { media, Thumb } from './kit';
import { useUi } from './ui';
import { errText } from './msg';
import './SourceReview.css';

const name = (path: string) => path.split(/[\\/]/).pop() || path;
const latest = (row: ReviewRow) => row.versions.at(-1)!;
const available = (row: ReviewRow) => row.state === 'open' || row.state === 'failed';
const clock = (s: number) => fmtClock(Math.round(s * 10) / 10, true);
const label = (v: ReviewVersion) => (v.round ? t('sr.round', { n: v.round }) : t('sr.original'));
const opText = (n: SourceEdit) =>
  [
    t(`sr.${n.op}`),
    n.start != null && clock(n.start),
    n.end != null && '– ' + clock(n.end),
    n.op === 'speed' && n.value + '×',
    n.op === 'extend' && '+' + n.value + 's',
    n.clip && name(n.clip.path),
  ]
    .filter(Boolean)
    .join(' ');

export function SourceReview() {
  const { client } = useEngine();
  const ui = useUi();
  const [data, setData] = useState<ReviewData>();
  const [batchId, setBatch] = useState(localStorage.getItem('review-batch'));
  const [selected, setSelected] = useState(localStorage.getItem('review-row'));
  const [busy, setBusy] = useState(false);
  const [capture, setCapture] = useState(false);
  const [error, setError] = useState('');
  const [rate, setRate] = useState(1);
  const batch = data?.batches.find((b) => b.id === batchId) ?? data?.batches[0];
  const rows = batch?.rows ?? [];
  const row = rows.find((r) => r.id === selected) ?? rows[0];
  const index = rows.indexOf(row);
  const ready = !!rows.length && rows.every((r) => r.state === 'done');
  const waiting = (rs: ReviewRow[]) => rs.filter((r) => r.state === 'queued' || r.state === 'running').length;
  const active = data?.batches.some((b) => waiting(b.rows));
  const locked = busy || capture;
  useEffect(() => {
    if (!client) return;
    let disposed = false;
    async function refresh() {
      try {
        const next = await client!.sourceReview();
        if (!disposed) setData((old) => (!old || next.revision >= old.revision ? next : old));
      } catch (e) {
        if (!disposed) setError(errText(e));
      }
    }
    void refresh();
    const id = active ? window.setInterval(refresh, 1200) : undefined;
    return () => {
      disposed = true;
      window.clearInterval(id);
    };
  }, [client, active]);
  useEffect(() => {
    document.querySelector('.sr-clip[aria-current="true"]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }, [row?.id]);
  function select(id: string) {
    setSelected(id);
    localStorage.setItem('review-row', id);
    setError('');
  }
  function switchBatch(id: string, rid: string) {
    setBatch(id);
    localStorage.setItem('review-batch', id);
    select(rid);
  }
  async function act(change: Record<string, unknown>) {
    if (!client || locked) return false;
    setBusy(true);
    setError('');
    try {
      const next = await client.sourceReview({ batch: batch?.id, round: batch?.round, row: row?.id, ...change });
      setData((old) => (!old || next.revision >= old.revision ? next : old));
      const b = change.action === 'new' ? next.batches[0] : next.batches.find((x) => x.id === batch?.id)!;
      if (change.action === 'new' || change.action === 'next') switchBatch(b.id, b.rows[0].id);
      if (change.action === 'add') select(b.rows[rows.length].id);
      if (change.action === 'submit' || change.action === 'keep') {
        const following = [...b.rows.slice(index + 1), ...b.rows.slice(0, index)].find(available);
        select(following?.id ?? b.rows[0].id);
      }
      return true;
    } catch (e) {
      setError(errText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function add(fresh: boolean, paths?: string[]) {
    try {
      const files = paths ?? (await window.desk.openFiles('review'));
      if (files.length > 100) {
        setError(t('sr.limit'));
        return;
      }
      if (paths && IS_LITE) await window.desk.grantAccess?.(files);
      if (files.length) await act({ action: fresh ? 'new' : 'add', paths: files });
    } catch (e) {
      setError(errText(e));
    }
  }
  return (
    <div
      className="scroll source-review"
      data-testid="source-workspace"
      data-own-drop
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        if (!locked)
          void add(!batch, [...e.dataTransfer.files].map((f) => window.desk.pathForFile?.(f) ?? '').filter(Boolean));
      }}
    >
      <header>
        <Film className="ico" />
        <h2>{t('sr.title')}</h2>
        {batch && (
          <>
            <select
              aria-label={t('sr.batch')}
              disabled={locked}
              value={batch.id}
              onChange={(e) => {
                const b = data!.batches.find((x) => x.id === e.target.value)!;
                switchBatch(b.id, b.rows[0].id);
              }}
            >
              {data?.batches.map((b) => (
                <option key={b.id} value={b.id}>
                  {name(b.rows[0].versions[0].path)} · {b.rows.length}
                </option>
              ))}
            </select>
            <span className="sp" />
            <button className="btn sm" disabled={locked} onClick={() => void add(false)}>
              <Plus className="ico" />
              {t('sr.add')}
            </button>
            <button className="btn ghost sm" disabled={locked} onClick={() => void add(true)}>
              {t('sr.new')}
            </button>
          </>
        )}
      </header>
      {error && <p role="alert">{error}</p>}
      {!batch && data && (
        <div className="sr-empty">
          <Film size={44} />
          <h2>{t('sr.intro')}</h2>
          <button className="btn primary lg" disabled={busy} onClick={() => void add(true)} data-testid="sr-choose">
            {t('sr.choose')}
          </button>
          <p className="muted">{t('sr.drop')}</p>
        </div>
      )}
      {batch && row && (
        <>
          <div className="sr-line">
            <strong>{t('sr.round', { n: batch.round })}</strong>
            <progress max={rows.length} value={rows.filter((r) => r.state === 'done').length} />
            <span>
              {rows.filter((r) => r.state === 'done').length} / {rows.length}
            </span>
            <span className="muted" aria-live="polite">
              {waiting(rows) > 0 ? t('sr.busy', { n: waiting(rows) }) : ready ? t('sr.ready') : null}
            </span>
            <span className="sp" />
            {ready && (
              <>
                <button
                  className="btn sm"
                  disabled={locked}
                  onClick={() => void act({ action: 'revise' })}
                  data-testid="sr-revise"
                >
                  {t('sr.revise')}
                </button>
                <button
                  className="btn sm"
                  disabled={locked}
                  onClick={() => void act({ action: 'next' })}
                  data-testid="sr-again"
                >
                  {t('sr.again', { n: batch.round + 1 })}
                </button>
                <button
                  className="btn primary sm"
                  data-testid="sr-home"
                  onClick={() => {
                    ui.setDropped(rows.map((r) => latest(r).path));
                    go({ name: 'home' });
                  }}
                >
                  {t('sr.handoff')}
                  <ArrowRight className="ico" />
                </button>
              </>
            )}
          </div>
          <div className="sr-layout">
            <div className="sr-queue">
              {' '}
              <div className="sr-line sr-switch">
                <button
                  className="btn sm"
                  aria-label={t('sr.previous')}
                  title={t('sr.previous')}
                  disabled={locked || index === 0}
                  onClick={() => select(rows[index - 1].id)}
                >
                  <ChevronLeft className="ico" />
                </button>
                <span>
                  {index + 1} / {rows.length}
                </span>
                <button
                  className="btn sm"
                  aria-label={t('sr.next')}
                  title={t('sr.next')}
                  disabled={locked || index === rows.length - 1}
                  onClick={() => select(rows[index + 1].id)}
                >
                  <ChevronRight className="ico" />
                </button>
              </div>
              <div className="sr-rail">
                {rows.map((r, i) => (
                  <button
                    type="button"
                    className={'sr-clip ' + r.state}
                    key={r.id}
                    disabled={locked}
                    aria-current={row.id === r.id}
                    data-testid={'sr-row-' + i}
                    onClick={() => select(r.id)}
                  >
                    <Thumb video={latest(r).path} ratio="4/3" className="sr-poster" />
                    <div>
                      <b title={r.versions[0].path}>{name(r.versions[0].path)}</b>
                      <small>
                        {fmtClock(latest(r).duration)} · {t(`sr.${r.state}`)}
                        {r.notes.length ? ' (' + r.notes.length + ')' : ''}
                      </small>
                    </div>
                    {r.state === 'done' && <Check className="ico" />}
                  </button>
                ))}
              </div>
            </div>
            <ReviewDesk
              key={row.id + '-' + batch.round + '-' + row.versions.length}
              {...{ row, rate, setRate, act, busy, setCapture }}
            />
          </div>
        </>
      )}
    </div>
  );
}

type DeskProps = {
  row: ReviewRow;
  rate: number;
  setRate: (v: number) => void;
  act: (v: Record<string, unknown>) => Promise<boolean>;
  busy: boolean;
  setCapture: (v: boolean) => void;
};

function ReviewDesk({ row, rate, setRate, act, busy, setCapture }: DeskProps) {
  const voice = useCreateEnabled();
  const video = useRef<HTMLVideoElement>(null);
  const compare = useRef<HTMLVideoElement>(null);
  const textBox = useRef<HTMLTextAreaElement>(null);
  const version = latest(row);
  const duration = version.duration;
  const [against, setAgainst] = useState(-1);
  const [time, setTime] = useState(0);
  const [error, setError] = useState('');
  const [capture, recording] = useState(false);
  const [draft, setDraft] = useState<Partial<SourceNote>>(() => JSON.parse(sessionStorage.getItem('sr-' + row.id) ?? '{}'));
  const op = draft.op ?? 'ai';
  const editing = available(row);
  const locked = capture || busy;
  const now = () => Math.min(duration, Math.round((video.current?.currentTime ?? 0) * 1000) / 1000);
  const pending = !!(draft.text || draft.op || draft.id);
  const pause = () => {
    video.current?.pause();
    return now();
  };
  const pin = () => {
    const at = pause();
    setDraft((old) => ({ ...old, at: old.text || old.id || capture ? (old.at ?? at) : at }));
  };
  const seek = (at: number, play = false) => {
    const v = video.current;
    if (v) {
      v.currentTime = at;
      if (play) void v.play();
      else v.pause();
    }
  };
  useEffect(() => {
    setCapture(capture);
    return () => setCapture(false);
  }, [capture, setCapture]);
  useEffect(() => {
    sessionStorage.setItem('sr-' + row.id, JSON.stringify(draft));
  }, [draft, row.id]);
  useEffect(() => {
    if (video.current) video.current.playbackRate = rate;
  }, [rate]);
  // Map through every intervening pass, skipping deleted time. Inserts have no earlier frame.
  function mapped(at: number) {
    for (let i = row.versions.length - 1; i > against && i > 0; i--) {
      const part = row.versions[i].mapping?.findLast((m) => m.offset <= at);
      if (!part || part.inserted) return null;
      at = part.start + (at - part.offset) * part.rate;
    }
    return at;
  }
  useEffect(() => {
    const player = video.current;
    if (!player || against < 0) return;
    let token = 0;
    const frame = () => {
      setTime(player.currentTime);
      token = player.requestVideoFrameCallback(frame);
    };
    token = player.requestVideoFrameCallback(frame);
    return () => player.cancelVideoFrameCallback(token);
  }, [against]);
  const match = against >= 0 ? mapped(time) : null;
  useEffect(() => {
    const v = compare.current;
    if (v && match !== null && Math.abs(v.currentTime - match) > 0.025) v.currentTime = match;
  }, [match, against]);
  function choose(next: EditOp) {
    const at = pause();
    setDraft((old) => ({
      ...old,
      op: next,
      at: old.at ?? at,
      start: next === 'insert' && old.op !== 'insert' ? (old.at ?? at) : (old.start ?? (next === 'cut' ? 0 : at)),
      end: old.end ?? (next === 'cut' ? at : Math.min(duration, at + 3)),
      value: next === 'extend' ? 10 : 1.5,
    }));
  }
  function mark(which: 'start' | 'end') {
    if (draft.text && op === 'ai') return;
    const pos = now();
    if (which === 'end') pause();
    setDraft((old) => ({
      ...old,
      at: pos,
      op: old.op === 'ai' || !old.op ? 'cut' : old.op,
      start: old.start ?? 0,
      end: old.end ?? duration,
      [which]: pos,
    }));
  }
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if (
        locked ||
        e.metaKey ||
        e.ctrlKey ||
        e.altKey ||
        (e.target instanceof HTMLElement && e.target.closest('input,textarea,select,[contenteditable=true]'))
      )
        return;
      const key = e.key.toLowerCase();
      if (key === ' ' && !(e.target instanceof HTMLButtonElement) && !(e.target instanceof HTMLVideoElement)) {
        e.preventDefault();
        if (video.current?.paused) void video.current.play();
        else pause();
      }
      if (!editing) return;
      if (key === 'i' || key === 'o') {
        e.preventDefault();
        mark(key === 'i' ? 'start' : 'end');
      }
      if (key === 'm' && op === 'ai') {
        e.preventDefault();
        pin();
        textBox.current?.focus();
      }
    };
    window.addEventListener('keydown', keys);
    return () => window.removeEventListener('keydown', keys);
  });
  async function pickInsert() {
    const at = draft.at ?? pause();
    const paths = await window.desk.openFiles('video');
    if (paths.length === 1) {
      setDraft({ ...draft, op: 'insert', at, start: op === 'insert' ? draft.start : at, clip: { path: paths[0] } });
      setError('');
    } else if (paths.length > 1) setError(t('sr.one'));
  }
  async function save() {
    const at = draft.at ?? pause();
    if (
      await act({
        ...draft,
        text: op === 'ai' || op === 'insert' ? draft.text : '',
        op,
        at,
        action: 'note',
        replace: draft.id,
        path: draft.clip?.path,
      })
    ) {
      setDraft({});
      sessionStorage.removeItem('sr-' + row.id);
      setError('');
      textBox.current?.blur();
    }
  }
  const valid = op === 'ai' ? !!draft.text?.trim() : op === 'insert' ? !!draft.clip : (draft.end ?? 0) > (draft.start ?? 0);
  const prev = row.versions[against];
  return (
    <>
      <section className="sr-main">
        <div className="sr-line">
          <b title={row.versions[0].path}>{name(row.versions[0].path)}</b>
          <span className="muted">{label(version)}</span>
          <span className="sp" />
          {row.versions.length > 1 && (
            <select
              aria-label={t('sr.compare')}
              value={against}
              onChange={(e) => setAgainst(+e.target.value)}
              data-testid="sr-compare"
            >
              <option value={-1}>{t('sr.compare')}</option>
              {row.versions.slice(0, -1).map((v, i) => (
                <option value={i} key={v.path}>
                  {t('sr.against')} {label(v)}
                </option>
              ))}
            </select>
          )}
          <button className="btn ghost sm" onClick={() => void window.desk.showItem(version.path)}>
            {t('sr.show')}
          </button>
        </div>
        <div className="sr-screen">
          {prev && (
            <div>
              <video
                ref={compare}
                muted
                playsInline
                src={media(prev.path)}
                style={{ visibility: match === null ? 'hidden' : 'visible' }}
                onLoadedMetadata={(e) => {
                  if (match !== null) e.currentTarget.currentTime = match;
                }}
              />
              <span>{match === null ? t('sr.unmatched') : label(prev)}</span>
            </div>
          )}
          <div>
            <video
              ref={video}
              controls
              playsInline
              src={media(version.path)}
              data-testid="sr-video"
              onError={() => setError(t('sr.bad'))}
              onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
              onSeeked={(e) => setTime(e.currentTarget.currentTime)}
              onLoadedMetadata={(e) => {
                e.currentTarget.playbackRate = rate;
              }}
            />
            {prev && <span>{label(version)}</span>}
          </div>
        </div>
        <div className="sr-timeline">
          {row.notes.map((n, i) => (
            <button
              key={n.id}
              style={{
                left: Math.min(98, (100 * (n.start ?? n.at)) / duration) + '%',
                width: n.end != null ? (100 * (n.end - (n.start ?? 0))) / duration + '%' : undefined,
              }}
              onClick={() => seek(n.start ?? n.at)}
              title={n.text || opText(n)}
            >
              {i + 1}
            </button>
          ))}
          <i style={{ left: Math.min(100, (time / duration) * 100) + '%' }} />
        </div>
        <div className="sr-line">
          <strong>
            {clock(time)} / {clock(duration)}
          </strong>
          <select aria-label={t('sr.rate')} value={rate} onChange={(e) => setRate(+e.target.value)}>
            {[0.5, 1, 1.5, 2, 3].map((v) => (
              <option value={v} key={v}>
                {v}×
              </option>
            ))}
          </select>
          <span className="sp" />
          {editing && (
            <>
              <button className="btn sm" disabled={locked || (op === 'ai' && !!draft.text)} onClick={() => mark('start')}>
                {t('sr.in')} <kbd>I</kbd>
              </button>
              <button className="btn sm" disabled={locked || (op === 'ai' && !!draft.text)} onClick={() => mark('end')}>
                {t('sr.out')} <kbd>O</kbd>
              </button>
              <button
                className="btn sm"
                data-testid="sr-cut"
                disabled={locked || pending || time < 0.1}
                onClick={() => {
                  const at = pause();
                  void act({ action: 'note', op: 'cut', at, start: 0, end: at });
                }}
              >
                {t('sr.head')}
              </button>
            </>
          )}
        </div>
        {error && <p role="alert">{error}</p>}
        {editing && (
          <div className="sr-compose">
            <div className="sr-line">
              {(['ai', 'cut', 'speed', 'extend', 'tilt', 'insert'] as const).map((x) => (
                <button
                  key={x}
                  className="btn ghost sm"
                  disabled={locked}
                  aria-pressed={x === op}
                  onClick={() => choose(x)}
                  data-testid={'sr-op-' + x}
                >
                  {t(`sr.${x}`)}
                </button>
              ))}
            </div>
            {op === 'ai' ? (
              <>
                <textarea
                  ref={textBox}
                  rows={1}
                  placeholder={t('sr.placeholder')}
                  aria-label={t('sr.ai')}
                  maxLength={1000}
                  value={draft.text ?? ''}
                  onFocus={pin}
                  onChange={(e) => setDraft({ ...draft, text: e.target.value })}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.nativeEvent.isComposing && !e.shiftKey && valid && !locked) {
                      e.preventDefault();
                      void save();
                    }
                  }}
                />
                <small>{t('sr.help')}</small>
                {draft.text && asksForInsert(draft.text) && (
                  <button className="btn sm" onClick={() => void pickInsert()}>
                    {t('sr.pick')} · {clock(draft.at ?? time)}
                  </button>
                )}
              </>
            ) : (
              <div className="sr-line">
                {(op === 'insert' ? (['start'] as const) : (['start', 'end'] as const)).map((k) => (
                  <label key={k}>
                    {t(`sr.${k}`)}{' '}
                    <input
                      type="number"
                      step=".1"
                      min={0}
                      max={duration}
                      value={draft[k] ?? 0}
                      onChange={(e) => setDraft({ ...draft, [k]: +e.target.value })}
                    />
                    <button className="btn ghost sm" onClick={() => setDraft({ ...draft, [k]: pause() })}>
                      {t('sr.here')}
                    </button>
                  </label>
                ))}
                {(op === 'extend' || op === 'speed') && (
                  <label>
                    {t(op === 'extend' ? 'sr.extra' : 'sr.speedValue')}{' '}
                    <input
                      type="number"
                      step=".1"
                      min={op === 'extend' ? 0.1 : 0.25}
                      max={op === 'extend' ? 60 : 4}
                      value={draft.value ?? 1}
                      onChange={(e) => setDraft({ ...draft, value: +e.target.value })}
                    />
                  </label>
                )}
                {op === 'insert' && draft.text && <span>{draft.text}</span>}
                {op === 'insert' && (
                  <button className="btn sm" onClick={() => void pickInsert()}>
                    {draft.clip ? name(draft.clip.path) : t('sr.pick')}
                  </button>
                )}
              </div>
            )}
            <div className="sr-line">
              {op === 'ai' && (
                <>
                  <button className="btn ghost sm" title={t('sr.pin')} onClick={() => setDraft({ ...draft, at: pause() })}>
                    {clock(draft.at ?? time)} · M
                  </button>
                  {voice && (
                    <div
                      onClickCapture={() => {
                        if (!capture) pin();
                      }}
                    >
                      <VoiceNote
                        id={null}
                        disabled={busy}
                        onCapture={recording}
                        onStart={() => video.current?.pause()}
                        onText={(text) => setDraft((old) => ({ ...old, text: [old.text, text].filter(Boolean).join(' ') }))}
                      />
                    </div>
                  )}
                </>
              )}
              <span className="sp" />
              {pending && (
                <button className="btn ghost sm" disabled={locked} onClick={() => setDraft({})}>
                  {t('sr.cancel')}
                </button>
              )}
              <button className="btn sm" data-testid="sr-save" disabled={!valid || locked} onClick={() => void save()}>
                {t(draft.id ? 'sr.update' : 'sr.save')}
              </button>
            </div>
          </div>
        )}
      </section>
      <aside>
        <div className="sr-line">
          <b>{editing || row.state !== 'done' ? t('sr.list') + ' · ' + row.notes.length : t('sr.current')}</b>
          <span className="sp" />
          <small>{t(`sr.${row.state}`)}</small>
        </div>
        {row.error && (
          <p role="alert">
            {t(`sr.${row.error}`)} {row.detail}
          </p>
        )}
        <div className="sr-notes">
          {editing && !row.notes.length && <p className="muted">{t('sr.empty')}</p>}
          {row.notes.map((n, i) => (
            <article key={n.id}>
              <button className="sr-jump" onClick={() => seek(n.start ?? n.at, true)} title={t('sr.play')}>
                {i + 1} · {n.op === 'ai' ? clock(n.at) : opText(n)}
              </button>
              {n.text && <p>{n.text}</p>}
              {editing && (
                <div className="sr-line">
                  <button
                    className="btn ghost sm"
                    disabled={locked || pending}
                    onClick={() => {
                      seek(n.at);
                      setDraft(n);
                    }}
                    aria-label={t('sr.edit')}
                  >
                    <Pencil className="ico" />
                  </button>
                  <button
                    className="btn ghost sm"
                    disabled={locked}
                    onClick={() => {
                      if (draft.id === n.id) setDraft({});
                      void act({ action: 'remove', note: n.id });
                    }}
                    aria-label={t('sr.remove')}
                  >
                    <Trash2 className="ico" />
                  </button>
                </div>
              )}
            </article>
          ))}
          {row.versions
            .slice(1)
            .reverse()
            .map((v) => (
              <details key={v.path} open={!editing && v === version}>
                <summary>
                  {label(v)} · {t('sr.history')}
                </summary>
                {v.edits?.map((edit, i) => (
                  <article key={i}>
                    {v.notes?.[i].text}
                    <p>{opText(edit)}</p>
                  </article>
                ))}
              </details>
            ))}
        </div>
        {editing ? (
          <>
            {pending && <small>{t('sr.draft')}</small>}
            <button
              className={'btn ' + (row.notes.length ? 'primary' : '')}
              data-testid="sr-submit"
              disabled={locked || pending}
              onClick={() => {
                pause();
                void act({ action: row.notes.length ? 'submit' : 'keep' });
              }}
            >
              {t(row.notes.length ? 'sr.submit' : 'sr.keep')}
              <ArrowRight className="ico" />
            </button>
          </>
        ) : (
          row.state !== 'done' && <small>{t('sr.waiting')}</small>
        )}
      </aside>
    </>
  );
}
