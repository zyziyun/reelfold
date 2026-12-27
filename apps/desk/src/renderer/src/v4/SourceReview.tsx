import { useCandidates } from './SourceReview.candidates';
import { previewRates, savedPreviewRate, useReviewPlayback } from './SourceReview.playback';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  ArrowRight,
  Check,
  ChevronLeft,
  ChevronRight,
  Film,
  AudioLines,
  LoaderCircle,
  RotateCw,
  RotateCcw,
  Play,
  Pause,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  Trash2,
} from 'lucide-react';
import {
  photoOptions,
  asksForInsert,
  asksForPhoto,
  asksForVideo,
  asksToExclude,
  selectedIndex,
  selectedVersion as latest,
  reviewName,
} from '../../../shared/sourceReview';
import type {
  ReviewData,
  ReviewHint,
  ReviewRow,
  ReviewVersion,
  SourceEdit,
  SourceNote,
  EditOp,
} from '../../../shared/sourceReview';
import { providerName } from '../../../shared/aiRoutes';
import { useAi } from '../lib/ai';
import { IS_LITE } from '../../../shared/edition';
import { useCreateEnabled } from '../create/flag';
import { VoiceNote } from '../create/learning/VoiceNote';
import { fmtClock, t } from '../i18n';
import { useHistory } from '../lib/history';
import { useEngine } from '../lib/engine';
import { media } from './kit';
import { MediaShelf, Attachments, PhotoPlayer, Poster, ArchiveBatches, finished, dragType } from './SourceReview.media';
import { errText } from './msg';
import { go, href } from '../lib/router';
import { useUi } from './ui';
import { composerKey, readDraft, reviewedFiles } from './reviewDraft';
import { levelPreview } from './SourceReview.level';
import './SourceReview.css';

const name = (path: string) => path.split(/[\\/]/).pop() || path;
const available = (row: ReviewRow) => row.state === 'open' || row.state === 'failed';
const clock = (s: number) => fmtClock(Math.round(s * 10) / 10, true);
const label = (v: ReviewVersion) => (v.round ? t('sr.round', { n: v.round }) : t('sr.original'));
const transcribing = (n: SourceNote) => n.voice === 'queued' || n.voice === 'running';
const voiceFailed = (n: SourceNote) => n.voice === 'failed' || n.voice === 'silence';
const modelHint = (reason: ReviewHint['reason']) => ['edge', 'edgeAll', 'blocked', 'focus', 'pattern'].includes(reason);
const groups: ['sr.repairGroup' | 'sr.styleGroup' | 'sr.gradeGroup', EditOp[]][] = [
  ['sr.repairGroup', ['crop', 'level', 'highlights', 'denoise', 'deflicker']],
  ['sr.styleGroup', ['tilt', 'triptych', 'extend']],
  ['sr.gradeGroup', ['warm', 'cool', 'mono']],
];

const opText = (n: SourceEdit, whole = false) =>
  [
    n.op === 'tilt' && n.motion !== 'tilt' ? t('sr.motion') : t(`sr.${n.op}`),
    !whole && n.start != null && clock(n.start),
    !whole && n.end != null && '– ' + clock(n.end),
    n.op === 'speed' && n.value + '×',
    ['extend', 'freeze', 'photo'].includes(n.op) && '+' + n.value + 's',
    n.side && t(`sr.${n.side}`),
    n.motion && n.motion !== 'tilt' && t(`sr.${n.motion}`),
    n.op === 'denoise' && n.value + ' dB',
    n.op === 'level' && n.value + '°',
    (n.op === 'crop' || n.op === 'tilt' || n.op === 'highlights') && n.value + '%',
    n.photos && '×' + n.photos.length,
    n.clip && n.trimOut != null && clock(n.trimIn ?? 0) + '–' + clock(n.trimOut),
    n.clip && name(n.clip.path),
  ]
    .filter(Boolean)
    .join(' ');

export function SourceReview() {
  const { client, subscribe } = useEngine();
  const ui = useUi();

  const history = useHistory();
  const [opening, setOpening] = useState(false);
  const [data, setData] = useState<ReviewData>();
  const revision = useRef(-1);
  function accept(next: ReviewData | null) {
    if (!next || next.revision <= revision.current) return;
    revision.current = next.revision;
    setData(next);
  }
  const [batchId, setBatch] = useState(localStorage.getItem('review-batch'));
  const [selected, setSelected] = useState(localStorage.getItem('review-row'));
  const [busy, setBusy] = useState(false);
  const [capture, setCapture] = useState(false);
  const [error, setError] = useState('');
  const [hideClips, setHideClips] = useState(localStorage.getItem('sr-hide-clips') === 'yes');
  const { routes } = useAi();
  const [auto, setAuto] = useState(localStorage.getItem('sr-screen') !== 'off');
  const [saved, setSaved] = useState('');
  const [resume, setResume] = useState(localStorage.getItem('sr-resume') !== 'off');
  const [autoplay, setAutoplay] = useState('');
  const [rate, setRate] = useState(savedPreviewRate);
  const batch = data?.batches.find((b) => b.id === batchId) ?? data?.batches[0];
  const rows = batch?.rows ?? [];
  const row = rows.find((r) => r.id === selected) ?? rows[0];
  const index = rows.indexOf(row);
  const kept = rows.filter((r) => r.state === 'done');
  const excluded = rows.filter((r) => r.state === 'rejected').length;
  const ready = !!batch && finished(batch) && kept.length > 0;
  const [importing, setImporting] = useState(false);
  const waiting = (rs: ReviewRow[]) => rs.filter((r) => r.state === 'queued' || r.state === 'running').length;
  const scanning =
    auto &&
    rows.some(
      (r) => r.state === 'open' && !latest(r).poster && (!latest(r).scan || latest(r).scan?.state === 'checking'),
    );
  const speech = data?.batches.some((b) => b.rows.some((r) => r.notes.some(transcribing)));
  const active = speech || scanning || data?.batches.some((b) => waiting(b.rows));
  const batchKey = batch?.id;
  const rowKey = row?.id;
  const round = batch?.round;
  const isOpen = row?.state === 'open';
  const source = row && latest(row).path;
  useEffect(() => {
    if (!client || !batchKey || !rowKey) return;
    let disposed = false;
    void client
      .reviewChanges(revision.current, { batch: batchKey, round, row: rowKey, enabled: auto })
      .then((next) => {
        if (!disposed) accept(next);
      })
      .catch((e) => {
        if (!disposed) setError(errText(e));
      });
    return () => {
      disposed = true;
    };
  }, [auto, client, batchKey, rowKey, round, source, isOpen, row?.turns, rows.length]);
  const locked = busy || capture || opening;
  async function openEditor() {
    if (!client || !batch || !row || locked) return;
    const from = location.hash;
    setOpening(true);
    setError('');
    try {
      let job = await client.openReviewed(batch.id, row.id, batch.round, latest(row).path);
      while (job.state === 'copying') {
        await new Promise((resolve) => window.setTimeout(resolve, 400));
        if (location.hash !== from) return;
        job = await client.importJob(job.job);
      }
      if (location.hash !== from) return;
      if (job.state !== 'done' || !job.item || !job.clip) throw new Error(job.error?.message || t('im.failed'));
      history.reload();
      go({ name: 'clip', id: job.item, clip: job.clip });
    } catch (e) {
      setError(errText(e));
    } finally {
      setOpening(false);
    }
  }
  // Push completion immediately. Poll only while active for incremental
  // scan progress and missed events. Never overlap large snapshots.
  const wake = useRef<() => void>(() => undefined);
  useEffect(() => {
    if (!client) return;
    let disposed = false;
    let loading = false;
    let again = false;
    async function refresh() {
      if (loading) {
        again = true;
        return;
      }
      loading = true;
      try {
        const next = await client!.reviewChanges(revision.current);
        if (!disposed) accept(next);
      } catch (e) {
        if (!disposed) setError(errText(e));
      } finally {
        loading = false;
        if (again && !disposed) {
          again = false;
          void refresh();
        }
      }
    }
    wake.current = refresh;
    let timer: number | undefined;
    const off = subscribe((event) => {
      if (event.type !== 'source-review' || event.revision <= revision.current || timer !== undefined) return;
      timer = window.setTimeout(() => {
        timer = undefined;
        void refresh();
      }, 80);
    });
    void refresh();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      off();
    };
  }, [client, subscribe]);
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => wake.current(), speech ? 500 : 1200);
    return () => window.clearInterval(id);
  }, [active, speech]);
  useEffect(() => {
    document.querySelector('.sr-clip[aria-current="true"]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }, [row?.id, hideClips]);
  const select = useCallback((id: string, play = false) => {
    setAutoplay(play ? id : '');
    setSelected(id);
    localStorage.setItem('review-row', id);
    setError('');
  }, []);
  function switchBatch(id: string, rid: string) {
    setSaved('');
    setBatch(id);
    localStorage.setItem('review-batch', id);
    select(rid);
  }
  function useInDraft() {
    try {
      const draft = readDraft();
      const files = reviewedFiles(draft.files ?? [], rows);
      sessionStorage.setItem(composerKey, JSON.stringify({ ...draft, files }));
      go({ name: 'home' });
      ui.toast(t('sr.draftReady'));
    } catch (e) {
      setError(errText(e));
    }
  }
  async function saveVideos(items: ReviewRow[]) {
    setBusy(true);
    setSaved('');
    setError('');
    let count = 0;
    let saving = items[0];
    try {
      const dir = await window.desk.exportFolder();
      if (!dir) return;
      for (const item of items) {
        saving = item;
        const { path, track } = latest(item);
        await window.desk.saveExport(path, dir, reviewName(item), !!track);
        count += track ? 2 : 1;
        setSaved(t('sr.savedFiles', { n: count }) + ' · ' + dir);
      }
    } catch (e) {
      setError(reviewName(saving) + ' · ' + errText(e));
    } finally {
      setBusy(false);
    }
  }
  async function act(change: Record<string, unknown>) {
    if (!client || busy || (capture && change.action !== 'voice')) return false;
    setBusy(true);
    setError('');
    if (change.action !== 'screen') setSaved('');
    try {
      const next = await client.sourceReview({ batch: batch?.id, round: batch?.round, row: row?.id, ...change });
      accept(next);
      if (change.action === 'archive') {
        if (next.nextBatch) switchBatch(next.nextBatch, next.batches[0].rows[0].id);
        setSaved(t('sr.archived') + ' · ' + next.archived);
        return true;
      }
      const b = change.action === 'new' ? next.batches[0] : next.batches.find((x) => x.id === batch?.id)!;
      if (change.action === 'new' || change.action === 'next')
        switchBatch(b.id, (b.rows.find(available) ?? b.rows[0]).id);
      if (change.action === 'add') select(b.rows[rows.length].id);
      if (change.action === 'submit' || change.action === 'keep' || change.action === 'reject') {
        const following = [...b.rows.slice(index + 1), ...b.rows.slice(0, index)].find(available);
        select(
          following?.id ??
            (row?.editingRound && b.rows.filter((r) => r.editingRound === row.editingRound).length === 1
              ? row.id
              : (b.rows.find((r) => r.state !== 'rejected') ?? b.rows[0]).id),
          resume && following?.state === 'open',
        );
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
      if (paths && IS_LITE) await window.desk.grantAccess?.(files);
      if (files.length) {
        setImporting(true);
        try {
          await act({ action: fresh ? 'new' : 'add', paths: files });
        } finally {
          setImporting(false);
        }
      }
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
        {batch?.origin ? (
          <a className="btn ghost sm" href={href({ name: 'clip', id: batch.origin.item, clip: batch.origin.clip })} data-testid="sr-back-project">
            <ChevronLeft className="ico" />{t('sr.backProject')}
          </a>
        ) : (
        <a className="btn ghost sm" href={href({ name: 'home' })} aria-label={t('nav.home')} data-testid="sr-home">
          <ChevronLeft className="ico" />{t('nav.home')}
        </a>
        )}
        <h2>{t(batch?.origin ? 'sr.reviewCut' : 'sr.title')}</h2>
        <label className="sr-ai-toggle" title={t('sr.localHint')}>
          <input
            type="checkbox"
            checked={auto}
            data-testid="sr-screen-switch"
            onChange={(e) => {
              setAuto(e.target.checked);
              localStorage.setItem('sr-screen', e.target.checked ? 'on' : 'off');
            }}
          />
          {t('sr.screen')}
          {routes?.routes.vision === 'ollama' && ' · Ollama'}
          {routes?.routes.vision === 'edit' && ' · ' + t('aiacc.stage.followEdit')}
        </label>
        <button className="link" data-testid="sr-ai-settings" disabled={locked} onClick={() => (location.hash = '#/settings/ai')}>
          {t('aiacc.stage.link')}
        </button>
        {batch && (
          <>
            <select
              aria-label={t('sr.batch')}
              disabled={locked}
              value={batch.id}
              onChange={(e) => {
                const b = data!.batches.find((x) => x.id === e.target.value)!;
                switchBatch(b.id, (b.rows.find(available) ?? b.rows[0]).id);
              }}
            >
              {data?.batches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.title ?? name(b.rows[0].versions[0].path)} · {b.rows.length}
                </option>
              ))}
            </select>
            <span className="sp" />
            <ArchiveBatches batches={data!.batches} current={batch.id} busy={locked} act={act} />
            <button className="btn sm" disabled={locked} data-testid="sr-add" onClick={() => void add(false)}>
              <Plus className="ico" />
              {t('sr.add')}
            </button>
            <button className="btn ghost sm" data-testid="sr-new" disabled={locked} onClick={() => void add(true)}>
              {t('sr.new')}
            </button>
          </>
        )}
      </header>
      {importing && <p role="status">{t('sr.importing')}</p>}
      {error && <p role="alert">{error}</p>}
      {saved && (
        <small className="sr-result" data-testid="sr-saved" role="status">
          {saved}
        </small>
      )}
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
          <div className="sr-line sr-status">
            <button
              type="button"
              className="btn ghost sm"
              data-testid="sr-queue-toggle"
              aria-expanded={!hideClips}
              onClick={() => {
                localStorage.setItem('sr-hide-clips', hideClips ? 'no' : 'yes');
                setHideClips(!hideClips);
              }}
            >
              {hideClips ? <PanelLeftOpen className="ico" /> : <PanelLeftClose className="ico" />}
              {t(hideClips ? 'sr.showQueue' : 'sr.hideQueue')}
            </button>
            {hideClips && (
              <div className="sr-line sr-hidden-controls">
                <button
                  className="btn sm"
                  title={t('sr.previous')}
                  aria-label={t('sr.previous')}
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
                  title={t('sr.next')}
                  aria-label={t('sr.next')}
                  disabled={locked || index === rows.length - 1}
                  onClick={() => select(rows[index + 1].id)}
                >
                  <ChevronRight className="ico" />
                </button>
              </div>
            )}
            <strong>{t('sr.round', { n: batch.round })}</strong>
            <progress
              max={rows.length}
              value={rows.filter((r) => r.state === 'done' || r.state === 'rejected').length}
            />
            <span>
              {rows.filter((r) => r.state === 'done' || r.state === 'rejected').length} / {rows.length}
            </span>
            <span className="muted" aria-live="polite">
              {waiting(rows) > 0 ? t('sr.busy', { n: waiting(rows) }) : ready ? t('sr.ready') : null}
            </span>
            <span className="sp" />
            {excluded > 0 && (
              <small>
                {t('sr.rejected')} {excluded}
              </small>
            )}
            {row.state === 'done' && (
              <>
                <button className="btn sm" data-testid="sr-editor" disabled={locked}
                  title={t('sr.openEditorHint')} onClick={() => void openEditor()}>
                  {t(opening ? 'sr.opening' : 'sr.openEditor')}
                </button>
                <button
                  className="btn sm"
                  disabled={locked}
                  data-testid="sr-save-one"
                  onClick={() => void saveVideos([row])}
                >
                  {t('sr.saveOne')}
                </button>
                <button
                  className="btn sm"
                  disabled={locked}
                  onClick={() => void act({ action: 'revise' })}
                  data-testid="sr-revise"
                >
                  {t('sr.revise')}
                </button>
                {latest(row).notes?.length || latest(row).settings ? (
                  <button
                    className="btn sm"
                    data-testid="sr-recut"
                    disabled={locked}
                    onClick={() => void act({ action: 'recut' })}
                  >
                    {t('sr.recut')}
                  </button>
                ) : null}
              </>
            )}
            {ready && (
              <>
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
                  data-testid="sr-save-all"
                  disabled={locked}
                  onClick={() => void saveVideos(kept)}
                >
                  {t('sr.saveAll', { n: kept.length })}
                </button>
                <button className="btn sm" data-testid="sr-compose" disabled={locked} onClick={useInDraft}>
                  {t('sr.toDraft')} <ArrowRight className="ico" />
                </button>
              </>
            )}
          </div>
          {!!batch.skipped?.length && (
            <small>
              {t('sr.skipped')} · {batch.skipped.join(', ')}
            </small>
          )}
          <div className="sr-layout" data-wide={hideClips}>
            <div className="sr-queue">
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
              <div className="sr-rail" hidden={hideClips}>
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
                    <Poster item={latest(r)} className="sr-poster" />
                    <div>
                      <b title={r.versions[0].path}>{i === 0 && batch.title ? batch.title : name(r.versions[0].path)}</b>
                      <small>
                        {latest(r).duration < 1 || latest(r).poster
                          ? clock(latest(r).duration)
                          : fmtClock(latest(r).duration)}{' '}
                        ·{' '}
                        {r.notes.some(voiceFailed)
                          ? t('sr.failed')
                          : r.notes.some(transcribing)
                            ? t('learning.transcribing')
                            : t(`sr.${r.state}`)}
                        {auto && r.state === 'open' && latest(r).scan?.state === 'checking' && ' · …'}
                        {auto &&
                          r.state === 'open' &&
                          !!latest(r).scan?.hints.length &&
                          ' · ✦ ' + latest(r).scan?.hints.length}
                        {r.notes.length ? ' (' + r.notes.length + ')' : ''}
                      </small>
                    </div>
                    {r.state === 'done' && <Check className="ico" />}
                  </button>
                ))}
              </div>
            </div>
            <ReviewDesk
              key={row.id + '-' + batch.round + '-' + selectedIndex(row) + '-' + row.versions.length}
              select={select}
              finishedCut={!!batch.origin && rows.length === 1}
              displayName={index === 0 ? batch.title : undefined}
              autoplay={autoplay === row.id && row.state === 'open'}
              {...{ resume, setResume, auto, rows }}
              {...{ row, rate, setRate, act, setCapture }}
              busy={busy || opening}
            />
          </div>
        </>
      )}
    </div>
  );
}

type DeskProps = {
  rows: ReviewRow[];
  row: ReviewRow;
  auto: boolean;
  resume: boolean;
  autoplay: boolean;
  finishedCut: boolean;
  displayName?: string;
  select: (id: string) => void;
  setResume: (v: boolean) => void;
  rate: number;
  setRate: (v: number) => void;
  act: (v: Record<string, unknown>) => Promise<boolean>;
  busy: boolean;
  setCapture: (v: boolean) => void;
};

function ReviewDesk({
  rows,
  auto,
  resume,
  autoplay,
  finishedCut,
  displayName,
  select,
  setResume,
  row,
  rate,
  setRate,
  act,
  busy,
  setCapture,
}: DeskProps) {
  const voice = useCreateEnabled();
  const video = useRef<HTMLVideoElement>(null);
  const compare = useRef<HTMLVideoElement>(null);
  const textBox = useRef<HTMLTextAreaElement>(null);
  const version = latest(row);
  const duration = version.duration;
  const [against, setAgainst] = useState(-1);
  const viewKey = 'sr-view-' + row.id + '-' + selectedIndex(row) + '-' + (row.editingRound ?? 0);
  const [time, setTime] = useState(0);
  // Capture the exact position on unmount, including a seek between timeupdate events.
  useEffect(() => {
    const player = video.current;
    return () => {
      if (player?.readyState) sessionStorage.setItem(viewKey, String(player.currentTime));
    };
  }, [viewKey]);
  const [error, setError] = useState('');
  const [capture, recording] = useState(false);
  const voiceError = row.notes.some(voiceFailed);
  const processingSpeech = row.notes.some(transcribing);
  const photoKey = 'photo-duration-' + row.id;
  const [photoLength, setPhotoLength] = useState(() => sessionStorage.getItem(photoKey) ?? String(version.duration));
  const still = version.kind === 'photo';
  const editing = available(row) && !still;
  const validLength = !still || (Number(photoLength) >= 0.1 && Number(photoLength) <= 60);
  const turns = row.turns ?? 0;
  const [natural, setNatural] = useState([version.width ?? 0, version.height ?? 0]);
  const [w, h] = turns % 2 ? [natural[1], natural[0]] : natural;
  const portrait = h > w;
  const [playing, setPlaying] = useState(false);
  const [over, setOver] = useState('');
  const render = !!(row.notes.length || turns || still);
  const [panel, setPanel] = useState<'hints' | 'notes'>(() => {
    const saved = sessionStorage.getItem(viewKey + '-panel');
    return saved === 'notes' || saved === 'hints' ? saved : row.notes.length ? 'notes' : 'hints';
  });
  useEffect(() => {
    sessionStorage.setItem(viewKey + '-panel', panel);
  }, [viewKey, panel]);
  const [focus, setFocus] = useState(() => sessionStorage.getItem(viewKey + '-focus') ?? '');
  const hintPanel = useRef<HTMLDivElement>(null);
  const scan = version.scan;
  const hints = scan?.hints ?? [];
  const showHints = editing && auto && panel === 'hints' && !row.error;
  useEffect(() => {
    if (showHints && focus)
      hintPanel.current?.querySelector('[data-focused=true]')?.scrollIntoView({ block: 'nearest' });
  }, [showHints, focus]);
  const why = (h: ReviewHint) => t(`sr.why_${h.reason}`);
  const count = row.notes.length;
  const prevCount = useRef(count);
  useEffect(() => {
    if (count > prevCount.current || row.error) setPanel('notes');
    prevCount.current = count;
  }, [count, row.error]);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const panel = list.current;
    if (!panel || showHints) return;
    const follow = () => {
      const issue = panel.querySelector<HTMLElement>('article[data-review=true]');
      if (issue) panel.scrollTop += issue.getBoundingClientRect().top - panel.getBoundingClientRect().top;
      else if (editing) panel.scrollTop = panel.scrollHeight;
    };
    follow();
    const observer = new ResizeObserver(follow);
    observer.observe(panel);
    return () => observer.disconnect();
  }, [row.notes.length, row.error, editing, showHints]);
  const [draft, setDraft] = useState<Partial<SourceNote>>(() =>
    JSON.parse(sessionStorage.getItem('sr-' + row.id) ?? '{}'),
  );
  const op = draft.op ?? 'ai';

  const locked = capture || busy;
  const candidates = useCandidates(video, 'sr-ranges-' + row.id + '-' + selectedIndex(row) + '-' + version.stamp,
    duration, locked, viewKey + '-ranges-' + version.stamp);
  const now = () => Math.min(duration, Math.round((video.current?.currentTime ?? 0) * 1000) / 1000);
  const pending = !!(draft.text || draft.op || draft.id);
  const pause = () => {
    video.current?.pause();
    return now();
  };
  const pin = () => {
    candidates.stop();
    const at = pause();
    setDraft((old) => ({ ...old, at: old.text || old.id || capture ? (old.at ?? at) : at }));
  };
  const seek = (at: number, play = false) => {
    candidates.stop();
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
  const temporary = useReviewPlayback(video, rate, locked);
  // Map through every intervening pass, skipping deleted time. Inserts have no earlier frame.
  function mapped(at: number) {
    for (let i = selectedIndex(row); i !== against; i = row.versions[i].parent ?? i - 1) {
      if (i <= 0) return null;
      const part = row.versions[i].mapping?.findLast((m) => m.offset <= at);
      if (!part || part.inserted) return null;
      at = part.start + (at - part.offset) * part.rate;
    }
    return at;
  }
  useEffect(() => {
    const player = video.current;
    if (!player || (against < 0 && op !== 'level')) return;
    let token = 0;
    const frame = () => {
      setTime(player.currentTime);
      token = player.requestVideoFrameCallback(frame);
    };
    token = player.requestVideoFrameCallback(frame);
    return () => player.cancelVideoFrameCallback(token);
  }, [against, op]);
  const match = against >= 0 ? mapped(time) : null;
  useEffect(() => {
    const v = compare.current;
    if (v && match !== null && Math.abs(v.currentTime - match) > 0.025) v.currentTime = match;
  }, [match, against]);
  const pinFrame = (by: number) => seek(Math.max(0, Math.min(duration, now() + by / (version.fps || 30))));
  const whole = draft.scope === 'clip';
  const fullSpeed = op === 'speed' && draft.scope !== 'point' && draft.start === 0 && draft.end === duration;
  const speedSpan = (draft.end ?? 0) - (draft.start ?? 0);
  const alreadySplit = row.notes.some((n) => n.id !== draft.id && (n.proposal?.op ?? n.op) === 'separate');
  function choose(next: EditOp) {
    const at = pause();
    const full = whole || next === 'separate' ||
      (next === 'speed' && draft.scope !== 'point' && draft.start == null && draft.end == null);
    setDraft((old) => ({
      id: old.id,
      scope: next === 'ai' ? old.scope : undefined,
      hint: old.hint,
      text: old.text,
      op: next,
      side: next === 'crop' ? 'right' : next === 'photo' ? 'center' : undefined,
      motion: next === 'freeze' ? 'pulse' : next === 'tilt' ? 'tilt' : next === 'level' ? 'straight' : undefined,
      at: old.at ?? at,
      start:
        full && !['photo', 'insert', 'freeze', 'cut'].includes(next)
          ? 0
          : ['photo', 'insert', 'freeze'].includes(next)
            ? (old.at ?? at)
            : (old.start ?? (next === 'cut' || next === 'denoise' ? 0 : (old.at ?? at))),
      end:
        full && next !== 'cut'
          ? duration
          : (old.end ?? (next === 'denoise' ? duration : next === 'cut' ? at : Math.min(duration, (old.at ?? at) + 3))),
      value:
        next === 'level'
          ? (hints.find((h) => h.reason === 'horizon')?.edit.value ?? 0)
          : next === 'highlights' ? 30 : next === 'extend'
          ? 10
          : next === 'speed'
            ? 1.5
            : next === 'crop'
              ? 15
              : next === 'freeze' || next === 'photo'
                ? 3
                : 12,
    }));
  }
  function mark(which: 'start' | 'end') {
    if (op === 'separate' || (draft.text && op === 'ai')) return;
    candidates.stop();
    const pos = now();
    if (which === 'end') pause();
    setDraft((old) => ({
      ...old,
      at: pos,
      scope: undefined,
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
        (e.target instanceof HTMLElement && e.target.closest('input,textarea,select,audio,[contenteditable=true]'))
      )
        return;
      const key = e.key.toLowerCase();
      if (key === ' ' && !(e.target instanceof HTMLButtonElement) && !(e.target instanceof HTMLVideoElement)) {
        e.preventDefault();
        if (video.current?.paused) void video.current.play();
        else pause();
      }
      if (key === ',' || key === '.') {
        e.preventDefault();
        pinFrame(key === ',' ? -1 : 1);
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
  async function pickInsert(note?: SourceNote) {
    const base = note?.request ? { ...note, ...note.request } : note ?? draft;
    const at = base.at ?? pause();
    pause();
    const paths = await window.desk.openFiles('video');
    if (paths.length === 1) {
      setDraft({
        ...base,
        op: 'insert',
        at,
        start: base.op === 'insert' ? base.start : at,
        trimIn: 0,
        trimOut: undefined,
        clip: { path: paths[0] },
      });
      setError('');
    } else if (paths.length > 1) setError(t('sr.one'));
  }
  async function pickPhotos(note?: SourceNote) {
    const base = note?.request ? { ...note, ...note.request } : note ?? draft;
    const at = base.at ?? pause();
    pause();
    const paths = await window.desk.openFiles('any');
    if (!paths.length) return;
    const defaults = photoOptions(base.text ?? '');
    setDraft({
      ...base,
      op: 'photo',
      at,
      start: base.op === 'photo' ? base.start : at,
      photos: paths.map((path) => ({ path })),
      side: base.side ?? defaults.side,
      value: base.op === 'photo' ? base.value : defaults.seconds,
      animate: base.animate ?? defaults.animate,
    });
    setError('');
  }
  async function save() {
    const at = draft.at ?? pause();
    if (
      await act({
        ...draft,
        text: draft.text ?? '',
        paths: draft.photos?.map((photo) => photo.path),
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
      if (resume && !draft.id && !draft.hint && video.current && !video.current.ended)
        void video.current.play().catch(() => {});
    }
  }
  function attach(item: ReviewVersion, note?: SourceNote, hint?: ReviewHint) {
    if (locked || !editing) return;
    const base = note?.request ? { ...note, ...note.request } : note ?? draft,
      photo = item.kind === 'photo';
    // Keep an AI suggestion pending. An attachment at its timestamp is an explicit, separate edit.
    if (hint) {
      if (pending) {
        setError(t('sr.draft'));
        return;
      }
      const at = hint.at;
      void act({
        action: 'note',
        at,
        start: at,
        ...(photo ? { op: 'photo', paths: [item.path] } : { op: 'insert', path: item.path }),
      }).then((ok) => {
        if (ok) setPanel('notes');
      });
      return;
    }
    const target = photo ? 'photo' : 'insert';
    if (note && pending) {
      setError(t('sr.draft'));
      return;
    }
    if (
      (base.op && base.op !== 'ai' && base.op !== target) ||
      base.proposal ||
      (base.op === 'ai' &&
        (photo ? asksForVideo(base.text ?? '') && !asksForPhoto(base.text ?? '') : asksForPhoto(base.text ?? '')))
    ) {
      setError(t('sr.incompatible'));
      return;
    }
    const at = base.at ?? now();
    const start = base.op === target ? (base.start ?? at) : at;
    const options = photoOptions(base.text ?? '');
    const paths = [...new Set([...(base.photos ?? []).map((p) => p.path), item.path])];
    const edit: Partial<SourceNote> = {
      id: base.id,
      text: base.text,
      at,
      start,
      op: target,
      ...(photo
        ? {
            photos: paths.map((path) => ({ path })),
            side: base.side ?? options.side,
            value: base.value ?? options.seconds,
            animate: base.animate ?? options.animate,
          }
        : { clip: { path: item.path, duration: item.duration }, trimIn: 0, trimOut: item.duration }),
    };
    setError('');
    if (note) {
      void act({ ...edit, action: 'note', replace: note.id, paths: photo ? paths : undefined, path: edit.clip?.path });
    } else {
      pause();
      setDraft(edit);
      setPanel('notes');
    }
  }
  // Playback ticks and typing update the current note, not every tile.
  // Read the latest attachment handler so a drop always uses the current draft.
  const attachRef = useRef(attach);
  useLayoutEffect(() => { attachRef.current = attach; });
  const addFromShelf = useCallback((item: ReviewVersion) => attachRef.current(item), []);

  function dropTarget(id: string, add: (v: ReviewVersion) => void) {
    return {
      'data-drop': over === id,
      onDragOver: (e: React.DragEvent<HTMLElement>) => {
        if (editing && e.dataTransfer.types.includes(dragType)) {
          e.preventDefault();
          e.dataTransfer.dropEffect = 'copy';
          setOver(id);
        }
      },
      onDragLeave: (e: React.DragEvent<HTMLElement>) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver('');
      },
      onDrop: (e: React.DragEvent<HTMLElement>) => {
        if (!e.dataTransfer.types.includes(dragType)) return;
        e.preventDefault();
        e.stopPropagation();
        setOver('');
        const asset = rows.find((r) => r.id === e.dataTransfer.getData(dragType) && r.state !== 'rejected');
        if (asset) add(asset.versions[0]);
      },
    };
  }
  function detach(n: SourceNote, path: string) {
    const paths = n.photos?.map((x) => x.path).filter((x) => x !== path);
    if (paths?.length) void act({ ...n, action: 'note', replace: n.id, paths });
    else if (n.text) void act({ action: 'note', op: 'ai', replace: n.id, at: n.at, text: n.text });
    else void act({ action: 'remove', note: n.id });
  }
  const spin = draft.motion === 'spin' || draft.motion === 'spinBack';
  const amountOk =
    op === 'level'
      ? draft.value != null && Math.abs(draft.value) <= 15 &&
        (spin ? (draft.end ?? 0) - (draft.start ?? 0) >= 1.5 : draft.value !== 0)
      : (op !== 'highlights' || (draft.value != null && draft.value >= 1 && draft.value <= 70)) &&
        (op !== 'speed' || (draft.value != null && draft.value >= 0.25 && draft.value <= 4)) &&
        (op !== 'separate' || (version.hasAudio !== false && !alreadySplit));
  const valid =
    op === 'ai'
      ? !!draft.text?.trim()
      : op === 'insert'
        ? !!draft.clip
        : op === 'photo'
          ? !!draft.photos?.length
          : op === 'freeze' || (amountOk && (draft.end ?? 0) > (draft.start ?? 0));
  async function queueVoice(dir: string) {
    if (resume && !draft.id && video.current && !video.current.ended) void video.current.play().catch(() => {});
    const ok = await act({
      action: 'voice',
      session_dir: dir,
      at: draft.at ?? now(),
      text: draft.text ?? '',
      scope: draft.scope,
      replace: draft.id,
    });
    if (ok) {
      setDraft({});
      sessionStorage.removeItem('sr-' + row.id);
      setError('');
      setPanel('notes');
    }
    return ok;
  }
  const point = ['insert', 'freeze', 'photo'].includes(op);
  const adjust = (n: SourceNote) => {
    if (!n.proposal) return;
    seek(n.proposal.start ?? n.at);
    setDraft({ id: n.id, at: n.at, text: n.text, ...n.proposal });
  };
  function jumpToHint(h: ReviewHint) {
    setFocus(h.id);
    sessionStorage.setItem(viewKey + '-focus', h.id);
    seek(h.at);
  }
  async function adopt(h: ReviewHint) {
    jumpToHint(h);
    if (await act({ action: 'note', hint: h.id, at: h.at, text: why(h), ...h.edit })) setPanel('notes');
  }
  const prev = row.versions[against];
  const inRange = editing && time >= (draft.start ?? 0) && time <= (draft.end ?? duration);
  const previewCrop = inRange && op === 'crop';
  const previewLevel = inRange && op === 'level' && !!w && !!h && amountOk;
  const transform = previewLevel ? levelPreview(draft, time, w, h) : undefined;
  const edge = { left: 'right', right: 'left', top: 'bottom', bottom: 'top', center: 'center' }[draft.side ?? 'center'];
  return (
    <>
      <section className="sr-main">
        <div className="sr-line">
          <b title={row.versions[0].path}>{displayName ?? name(row.versions[0].path)}</b>
          <span className="muted">{label(version)}</span>
          {!!w && (
            <small data-testid="sr-orientation">
              {t(w === h ? 'sr.square' : portrait ? 'sr.portrait' : 'sr.landscape')}
            </small>
          )}
          {available(row) &&
            (['ccw', 'cw'] as const).map((d) => (
              <button
                className="btn ghost sm"
                key={d}
                title={t(`sr.${d}`)}
                aria-label={t(`sr.${d}`)}
                disabled={locked}
                data-testid={'sr-' + d}
                onClick={() => void act({ action: 'configure', turns: (turns + (d === 'cw' ? 1 : 3)) % 4 })}
              >
                {d === 'cw' ? <RotateCw className="ico" /> : <RotateCcw className="ico" />}
              </button>
            ))}
          <span className="sp" />
          {row.versions.length > 1 && (
            <select
              aria-label={t('sr.compare')}
              value={against}
              onChange={(e) => setAgainst(+e.target.value)}
              data-testid="sr-compare"
            >
              <option value={-1}>{t('sr.compare')}</option>
              {row.versions.map((v, i) =>
                i === selectedIndex(row) ? null : (
                  <option value={i} key={v.path}>
                    {t('sr.against')} {label(v)}
                  </option>
                ),
              )}
            </select>
          )}
          {against >= 0 && !prev?.poster && row.state === 'done' && (
            <button
              className="btn sm"
              data-testid="sr-restore"
              onClick={() => void act({ action: 'restore', version: against })}
            >
              {t('sr.restore')}
            </button>
          )}
          <button className="btn ghost sm" onClick={() => void window.desk.showItem(version.path)}>
            {t('sr.show')}
          </button>
        </div>
        {still ? (
          <PhotoPlayer
            item={version}
            turns={turns}
            disabled={locked || !available(row)}
            act={act}
            text={photoLength}
            setText={(v) => {
              setPhotoLength(v);
              sessionStorage.setItem(photoKey, v);
            }}
          />
        ) : (
          <>
            <div className="sr-screen" data-portrait={portrait}>
              {prev && (
                <div>
                  {prev.poster ? (
                    <img src={media(prev.poster)} alt={label(prev)} />
                  ) : (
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
                  )}
                  <span>{match === null ? t('sr.unmatched') : label(prev)}</span>
                </div>
              )}
              <div className="sr-viewport">
                <div
                  className="sr-frame"
                  style={{
                    width: w && h ? 'min(100cqw,' + (100 * w) / h + 'cqh)' : '100%',
                    aspectRatio: w && h ? String(w / h) : undefined,
                    height: w && h ? undefined : '100%',
                    overflow: 'hidden',
                  }}
                >
                  <div
                    className="sr-center"
                    style={
                      previewCrop
                        ? {
                            transform: 'scale(' + 100 / (100 - Math.min(60, Math.max(1, draft.value ?? 15))) + ')',
                            transformOrigin: edge,
                          }
                        : { transform }
                    }
                  >
                    <video
                      style={{
                        rotate: turns * 90 + 'deg',
                        width: turns % 2 && w ? (h / w) * 100 + '%' : '100%',
                        height: turns % 2 && h ? (w / h) * 100 + '%' : '100%',
                      }}
                      ref={video}
                      controlsList="noplaybackrate"
                      controls={!previewCrop && !previewLevel && !turns}
                      onPlay={() => setPlaying(true)}
                      onPause={() => setPlaying(false)}
                      onClick={() => {
                        if (turns || previewCrop || previewLevel) {
                          if (playing) pause();
                          else void video.current?.play();
                        }
                      }}
                      autoPlay={autoplay}
                      playsInline
                      src={media(version.path)}
                      data-testid="sr-video"
                      onError={() => setError(t('sr.bad'))}
                      onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
                      onSeeked={(e) => setTime(e.currentTarget.currentTime)}
                      onLoadedMetadata={(e) => {
                        e.currentTarget.playbackRate = rate;
                        const saved = Number(sessionStorage.getItem(viewKey));
                        if (saved > 0 && (saved < duration || !autoplay))
                          e.currentTarget.currentTime = Math.min(saved, duration);
                        if (!version.width) setNatural([e.currentTarget.videoWidth, e.currentTarget.videoHeight]);
                      }}
                    />
                  </div>
                  {inRange && op === 'level' && <div className="sr-guides" aria-hidden="true" />}
                </div>
                {prev && <span>{label(version)}</span>}
                {temporary != null && <span className="sr-boost" data-testid="sr-boost">{temporary}×</span>}
              </div>
            </div>
            {(!!turns || previewCrop || previewLevel) && (
              <div className="sr-line sr-transport">
                <button
                  className="btn sm"
                  aria-label={t('sr.playToggle')}
                  data-testid="sr-play"
                  onClick={() => {
                    if (playing) pause();
                    else void video.current?.play();
                  }}
                >
                  {playing ? <Pause size={15} /> : <Play size={15} />}
                </button>
                <input
                  type="range"
                  min={0}
                  max={duration}
                  step={1 / (version.fps ?? 30)}
                  value={time}
                  aria-label={t('sr.range')}
                  onChange={(e) => seek(+e.target.value)}
                />
              </div>
            )}
            <div className="sr-timeline">
              {editing &&
                auto &&
                hints.map((h) => (
                  <button
                    type="button"
                    className="sr-ai-tick"
                    key={h.id}
                    title={clock(h.at) + ' · ' + why(h)}
                    style={{ left: Math.min(98, (100 * h.at) / duration) + '%' }}
                    onClick={() => {
                      setPanel('hints');
                      jumpToHint(h);
                    }}
                  >
                    ✦
                  </button>
                ))}
              {row.notes.map((note, i) => {
                const n = note.choice === 'original' || !note.proposal ? note : note.proposal;
                return (
                  <button
                    key={note.id}
                    data-op={n.op}
                    style={{
                      left: Math.min(98, (100 * (n.start ?? note.at)) / duration) + '%',
                      width: n.end != null ? (100 * (n.end - (n.start ?? 0))) / duration + '%' : undefined,
                      top: 2 + (i % 2) * 13,
                    }}
                    onClick={() => seek(n.start ?? note.at)}
                    title={opText(n) + ' ' + note.text}
                  >
                    {i + 1}
                  </button>
                );
              })}
              {editing && draft.start != null && (
                <span
                  className="sr-selection"
                  style={{
                    left: (draft.start / duration) * 100 + '%',
                    width:
                      Math.max(
                        0.5,
                        (((point ? draft.start : (draft.end ?? draft.start)) - draft.start) / duration) * 100,
                      ) + '%',
                  }}
                />
              )}
              <i style={{ left: Math.min(100, (time / duration) * 100) + '%' }} />
            </div>
            <div className="sr-line">
              <strong>
                {clock(time)} / {clock(duration)}
              </strong>
              <button
                className="btn ghost sm"
                aria-label={t('sr.prevFrame')}
                title={t('sr.prevFrame') + ' (,)'}
                onClick={() => pinFrame(-1)}
              >
                ‹
              </button>
              <button
                className="btn ghost sm"
                aria-label={t('sr.nextFrame')}
                title={t('sr.nextFrame') + ' (.)'}
                onClick={() => pinFrame(1)}
              >
                ›
              </button>
              <label className="sr-auto" title={t('sr.boostHint')}>
                {t('sr.previewRate')}
                <select
                  aria-label={t('sr.rate')}
                  data-testid="sr-rate"
                  value={rate}
                  onChange={(e) => {
                    setRate(+e.target.value);
                    localStorage.setItem('sr-preview-rate', e.target.value);
                    e.currentTarget.blur();
                  }}
                >
                  {previewRates.map((v) => (
                    <option value={v} key={v}>{v}×</option>
                  ))}
                </select>
                <kbd>← →</kbd>
              </label>
              <label className="sr-auto" title={t('sr.autoHint')}>
                <input
                  type="checkbox"
                  checked={resume}
                  onChange={(e) => {
                    setResume(e.target.checked);
                    localStorage.setItem('sr-resume', e.target.checked ? 'on' : 'off');
                  }}
                />
                {t('sr.auto')}
              </label>
              <span className="sp" />
              {editing && (
                <>
                  <button
                    className="btn sm"
                    disabled={locked || op === 'separate' || (op === 'ai' && !!draft.text)}
                    onClick={() => mark('start')}
                  >
                    {t('sr.in')} <kbd>I</kbd>
                  </button>
                  <button
                    className="btn sm"
                    disabled={locked || op === 'separate' || (op === 'ai' && !!draft.text)}
                    onClick={() => mark('end')}
                  >
                    {t('sr.out')} <kbd>O</kbd>
                  </button>
                  <button
                    className="btn sm"
                    data-testid="sr-cut"
                    disabled={locked || pending || time < 0.1}
                    onClick={() => {
                      const at = pause();
                      void act({ action: 'note', op: 'cut', at, start: 0, end: at }).then((ok) => {
                        if (ok && resume) void video.current?.play().catch(() => {});
                      });
                    }}
                  >
                    {t('sr.head')}
                  </button>
                </>
              )}
            </div>
          </>
        )}
        {!still && candidates.controls}
        {error && <p role="alert">{error}</p>}
        {editing && (
          <div className="sr-compose">
            <div className="sr-line sr-tools">
              {(['ai', 'cut', 'speed', 'separate', 'freeze', 'photo', 'insert'] as const).map((x) => (
                <button
                  key={x}
                  className="btn ghost sm"
                  disabled={locked || (x === 'separate' && (version.hasAudio === false || alreadySplit))}
                  title={x === 'separate' ? t(version.hasAudio === false ? 'sr.noAudio' : 'sr.splitHint') : undefined}
                  aria-pressed={x === op}
                  onClick={() => choose(x)}
                  data-testid={'sr-op-' + x}
                >
                  {t(`sr.${x}`)}
                </button>
              ))}
              <select
                data-testid="sr-more"
                aria-label={t('sr.more')}
                disabled={locked}
                value={groups.some(([, ops]) => ops.includes(op)) ? op : ''}
                onChange={(e) => choose(e.target.value as EditOp)}
              >
                <option value="" disabled>
                  {t('sr.more')}
                </option>
                {groups.map(([group, ops]) => (
                  <optgroup key={group} label={t(group)}>
                    {ops.map((x) => (
                      <option key={x} value={x}>
                        {x === 'tilt' ? t('sr.motion') : t(`sr.${x}`)}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </div>
            {op === 'ai' ? (
              <>
                <textarea
                  ref={textBox}
                  rows={1}
                  placeholder={t(whole ? 'sr.wholeExample' : 'sr.placeholder')}
                  disabled={locked}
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
                {voice && <small>{t('sr.autoHint')}</small>}
                {draft.text && asksForPhoto(draft.text) ? (
                  <button className="btn sm" data-testid="sr-pick-photos" onClick={() => void pickPhotos()}>
                    {t('sr.pickPhotos')}
                  </button>
                ) : (
                  draft.text &&
                  asksForInsert(draft.text) && (
                    <button className="btn sm" onClick={() => void pickInsert()}>
                      {t('sr.pick')} · {clock(draft.at ?? time)}
                    </button>
                  )
                )}
              </>
            ) : op === 'separate' ? (
              <small className="muted">{t('sr.splitHint')}</small>
            ) : (
              <div className="sr-line">
                {!point && op !== 'cut' && (
                  <button
                    className="btn ghost sm"
                    data-testid="sr-whole"
                    aria-pressed={op === 'speed' ? fullSpeed : draft.start === 0 && draft.end === duration}
                    disabled={locked}
                    onClick={() => setDraft({ ...draft, start: 0, end: duration, scope: undefined })}
                  >
                    {t('sr.whole')}
                  </button>
                )}
                {op === 'speed' && (
                  <button
                    className="btn ghost sm"
                    data-testid="sr-speed-range"
                    aria-pressed={!fullSpeed}
                    disabled={locked}
                    onClick={() => setDraft({ ...draft, scope: 'point' })}
                  >
                    {t('sr.range')}
                  </button>
                )}
                {!fullSpeed && (point ? (['start'] as const) : (['start', 'end'] as const)).map((k) => (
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
                      step={op === 'speed' ? 0.05 : 0.1}
                      min={op === 'extend' ? 0.1 : 0.25}
                      max={op === 'extend' ? 60 : 4}
                      value={draft.value ?? 1}
                      onChange={(e) => setDraft({ ...draft, value: +e.target.value })}
                    />
                  </label>
                )}
                {op === 'speed' && [0.5, 1, 1.5, 2, 4].map((value) => (
                  <button
                    className="btn ghost sm"
                    key={value}
                    data-testid={'sr-speed-' + value}
                    aria-pressed={draft.value === value}
                    onClick={() => setDraft({ ...draft, value })}
                  >
                    {value}×
                  </button>
                ))}
                {['freeze', 'photo', 'crop', 'tilt', 'denoise'].includes(op) && (
                  <label>
                    {t(op === 'denoise' ? 'sr.db' : point ? 'sr.seconds' : 'sr.strength')}{' '}
                    <input
                      type="number"
                      step={point ? 0.1 : 1}
                      value={draft.value ?? 3}
                      onChange={(e) => setDraft({ ...draft, value: +e.target.value })}
                    />
                  </label>
                )}
                {(op === 'level' || op === 'highlights') && (
                  <label>
                    {t(op === 'level' ? 'sr.angle' : 'sr.strength')}{' '}
                    <input
                      type="number"
                      data-testid="sr-amount"
                      min={op === 'level' ? -15 : 1}
                      max={op === 'level' ? 15 : 70}
                      step={op === 'level' ? 0.1 : 1}
                      value={draft.value ?? ''}
                      onChange={(e) => setDraft({ ...draft, value: e.target.value === '' ? undefined : +e.target.value })}
                    />
                  </label>
                )}
                {(op === 'freeze' || op === 'tilt' || op === 'level') && (
                  <select
                    aria-label={t('sr.motion')}
                    value={draft.motion}
                    onChange={(e) => setDraft({ ...draft, motion: e.target.value as SourceEdit['motion'] })}
                  >
                    {(op === 'freeze'
                      ? (['still', 'pulse', 'push'] as const)
                      : op === 'level'
                        ? (['straight', 'settle', 'levelPulse', 'spin', 'spinBack'] as const)
                        : (['tilt', 'push', 'nw', 'ne', 'sw', 'se', 'rotate', 'parallax', 'pulse'] as const)
                    ).map((x) => (
                      <option key={x} value={x}>
                        {t(`sr.${x}`)}
                      </option>
                    ))}
                  </select>
                )}
                {(op === 'photo' || op === 'crop') && (
                  <select
                    aria-label={t('sr.placement')}
                    value={draft.side}
                    onChange={(e) => setDraft({ ...draft, side: e.target.value as SourceEdit['side'] })}
                  >
                    {(op === 'photo'
                      ? (['left', 'center', 'right'] as const)
                      : (['left', 'right', 'top', 'bottom'] as const)
                    ).map((x) => (
                      <option key={x} value={x}>
                        {t(`sr.${x}`)}
                      </option>
                    ))}
                  </select>
                )}
                {op === 'photo' && (
                  <>
                    <label>
                      <input
                        type="checkbox"
                        checked={draft.animate ?? true}
                        onChange={(e) => setDraft({ ...draft, animate: e.target.checked })}
                      />
                      {t('sr.animate')}
                    </label>
                    <button className="btn sm" onClick={() => void pickPhotos()}>
                      {draft.photos?.length ? draft.photos.map((x) => name(x.path)).join(' · ') : t('sr.pickPhotos')}
                    </button>
                  </>
                )}
                {op === 'insert' &&
                  draft.clip &&
                  (['trimIn', 'trimOut'] as const).map((k) => (
                    <label key={k}>
                      {t(`sr.${k}`)}
                      <input
                        type="number"
                        step=".1"
                        min={0}
                        value={draft[k] ?? ''}
                        placeholder={k === 'trimOut' ? t('sr.untilEnd') : '0'}
                        onChange={(e) =>
                          setDraft({ ...draft, [k]: e.target.value === '' ? undefined : +e.target.value })
                        }
                      />
                    </label>
                  ))}

                {op === 'insert' && (
                  <button className="btn sm" onClick={() => void pickInsert()}>
                    {draft.clip ? name(draft.clip.path) : t('sr.pick')}
                  </button>
                )}
              </div>
            )}
            {(op === 'level' || op === 'highlights') && (
              <div className="sr-line">
                <input
                  aria-label={t(op === 'level' ? 'sr.angle' : 'sr.strength')}
                  type="range"
                  style={{ flex: 1 }}
                  min={op === 'level' ? -15 : 1}
                  max={op === 'level' ? 15 : 70}
                  step={op === 'level' ? 0.1 : 1}
                  value={draft.value ?? 0}
                  onChange={(e) => setDraft({ ...draft, value: +e.target.value })}
                />
                <small className="muted">{t(op === 'highlights' ? 'sr.lightsHelp' : spin ? 'sr.spinHelp' : 'sr.angleHelp')}</small>
              </div>
            )}
            {!point && !fullSpeed && op !== 'ai' && op !== 'separate' && (
              <div className="sr-ranges">
                {(['start', 'end'] as const).map((k) => (
                  <input
                    key={k}
                    type="range"
                    aria-label={t('sr.range') + ' ' + t(`sr.${k}`)}
                    min={0}
                    max={duration}
                    step={1 / (version.fps || 30)}
                    value={draft[k] ?? 0}
                    onChange={(e) => {
                      const v = +e.target.value;
                      setDraft({ ...draft, [k]: v });
                      seek(v);
                    }}
                  />
                ))}
              </div>
            )}
            <Attachments
              note={draft}
              rows={rows}
              remove={
                locked
                  ? undefined
                  : (path) =>
                      setDraft({ ...draft, photos: draft.photos?.filter((p) => p.path !== path), clip: undefined })
              }
            />
            <div className="sr-line">
              {op === 'ai' && (
                <>
                  <button
                    className="btn ghost sm"
                    title={t('sr.pin')}
                    data-testid="sr-point"
                    disabled={locked}
                    aria-pressed={!whole}
                    onClick={() => setDraft({ ...draft, scope: 'point', at: pause() })}
                  >
                    {clock(draft.at ?? time)} · M
                  </button>
                  <button
                    className="btn ghost sm"
                    data-testid="sr-whole"
                    aria-pressed={whole}
                    disabled={locked}
                    onClick={() => {
                      setDraft({ ...draft, scope: 'clip', at: draft.at ?? now() });
                      textBox.current?.focus();
                    }}
                  >
                    {t('sr.whole')}
                  </button>
                  {voice && (
                    <VoiceNote
                      id={null}
                      disabled={busy || (!draft.id && count >= 40)}
                      onCapture={recording}
                      onStart={pin}
                      onRecorded={queueVoice}
                    />
                  )}
                </>
              )}
              {op === 'speed' && valid && draft.value != null && (
                <small className="sr-duration" title={t('sr.speedHelp')}>
                  {clock(speedSpan)} → {clock(speedSpan / draft.value)}
                </small>
              )}
              <span className="sp" />
              {pending && (
                <button className="btn ghost sm" disabled={locked} onClick={() => setDraft({})}>
                  {t('sr.cancel')}
                </button>
              )}
              {op === 'cut' && !draft.id && !draft.hint && !draft.text &&
                candidates.add(draft.start, draft.end, () => setDraft({}))}
              <button className="btn sm" data-testid="sr-save" disabled={!valid || locked} onClick={() => void save()}>
                {t(draft.hint ? 'sr.adopt' : draft.id ? 'sr.update' : 'sr.save')}
              </button>
            </div>
          </div>
        )}
      </section>
      <aside>
        {editing && auto && !row.error ? (
          <div className="sr-panels">
            <button type="button" data-testid="sr-hints" aria-pressed={showHints} onClick={() => setPanel('hints')}>
              {t('sr.hints')} · {scan?.state === 'checking' && !hints.length ? '…' : hints.length}
            </button>
            <button type="button" data-testid="sr-notes" aria-pressed={!showHints} onClick={() => setPanel('notes')}>
              {t('sr.list')} · {count}
            </button>
          </div>
        ) : (
          <div className="sr-line">
            <b>{editing || row.state !== 'done' ? t('sr.list') + ' · ' + row.notes.length : t('sr.current')}</b>
            <span className="sp" />
            <small>{t(`sr.${row.state}`)}</small>
          </div>
        )}
        {row.error && row.state !== 'rejected' && (
          <p role="alert">
            {t(`sr.${row.error}`)} {row.detail}
          </p>
        )}
        {showHints && (
          <div ref={hintPanel} className="sr-suggestions" data-testid="sr-suggestions">
            <small aria-live="polite">
              {!scan || scan.state === 'checking'
                ? scan?.progress
                  ? [scan.progress.model, scan.progress.sampled + '/' + scan.progress.total, t('sr.checking')].join(' · ')
                  : t('sr.checking')
                : scan.state === 'failed'
                  ? t('sr.scanFailed')
                  : !scan.vision
                    ? t(scan.localUnavailable ? 'sr.visionUnavailable' : 'sr.basic')
                    : [providerName(scan.provider), scan.model, t('sr.jumpHint')].filter(Boolean).join(' · ')}
            </small>
            {scan && scan.state !== 'checking' && (
              <button
                className="btn sm"
                disabled={locked}
                onClick={() => {
                  if (!hints.length || window.confirm(t('sr.rescan'))) void act({ action: 'screen', enabled: true, retry: true });
                }}
              >
                {t('sr.tryScan')}
              </button>
            )}
            {hints.map((h) => (
              <article key={h.id} {...dropTarget(h.id, (v) => attach(v, undefined, h))} data-focused={focus === h.id}>
                <button
                  type="button"
                  className="sr-find"
                  data-testid={'sr-find-' + h.reason}
                  onClick={() => jumpToHint(h)}
                >
                  <b>
                    {h.scope === 'clip' && t('sr.whole') + ' · '}
                    {clock(h.at)} · {modelHint(h.reason) ? t('sr.fromAI') : t('sr.localCheck')}
                  </b>
                  <span>{why(h)}</span>
                  <small>{opText(h.edit)}</small>
                </button>
                <div className="sr-choices">
                  {h.edit.op === 'reject' ? (
                    <button
                      data-testid="sr-ai-reject"
                      disabled={pending || locked}
                      onClick={() => {
                        pause();
                        void act({ action: 'reject' });
                      }}
                    >
                      {t('sr.reject')}
                    </button>
                  ) : (
                    <>
                      <button data-testid="sr-adopt" disabled={pending || locked} onClick={() => void adopt(h)}>
                        {t('sr.adopt')}
                      </button>
                      <button
                        data-testid="sr-tune"
                        disabled={pending || locked}
                        onClick={() => {
                          jumpToHint(h);
                          setDraft({ hint: h.id, at: h.at, text: why(h), ...h.edit });
                        }}
                      >
                        {t('sr.tune')}
                      </button>
                    </>
                  )}
                  <button
                    data-testid="sr-dismiss"
                    disabled={pending || locked}
                    onClick={() => void act({ action: 'dismiss', hint: h.id })}
                  >
                    {t('sr.dismiss')}
                  </button>
                </div>
              </article>
            ))}
            {scan?.state === 'ready' && !hints.length && <p className="muted">{t('sr.clear')}</p>}
            {!!hints.length && <small>{t('sr.unused')}</small>}
          </div>
        )}
        <div className="sr-notes" ref={list} hidden={showHints}>
          {still && available(row) && <p className="muted">{t('sr.photoHint')}</p>}
          {row.state === 'rejected' && <small>{t('sr.excludeInfo')}</small>}
          {editing && !row.notes.length && <p className="muted">{t('sr.empty')}</p>}
          {row.notes.map((n, i) => (
            <article
              key={n.id}
              {...(!n.voice && dropTarget(n.id, (v) => attach(v, n)))}
              data-testid="sr-note"
              data-review={n.review}
              data-op={n.proposal?.op ?? n.op}
            >
              <button
                className="sr-jump"
                onClick={() => seek(n.origin ? n.at : (n.proposal?.start ?? n.request?.start ?? n.start ?? n.at))}
                title={n.clip ? name(n.clip.path) : t('sr.locate')}
              >
                {i + 1} · {n.scope === 'clip' && t('sr.whole')}
                {n.op === 'ai'
                  ? n.scope !== 'clip' && clock(n.at)
                  : (n.scope === 'clip' ? ' · ' : '') + opText(n, n.scope === 'clip')}
              </button>
              {n.scope !== 'clip' && !still && candidates.add(n.proposal?.start ?? n.start, n.proposal?.end ?? n.end)}
              {n.fromModel && !n.origin && <small className="sr-by">{t('sr.fromAI')}</small>}
              {n.origin && <small className="sr-by">{modelHint(n.origin) ? t('sr.fromAI') : t('sr.localCheck')}</small>}
              {transcribing(n) && (
                <div className="sr-transcribing" data-testid="sr-transcribing" role="status">
                  <LoaderCircle size={14} />
                  {n.voice === 'queued' ? t('sr.speechQueued') : t('learning.transcribing')}
                </div>
              )}
              {voiceFailed(n) && (
                <div className="sr-voice-retry" role="alert">
                  {t(n.voice === 'silence' ? 'sr.silence' : 'sr.speech')}
                  {editing && (
                    <button
                      className="btn sm"
                      data-testid="sr-retry-voice"
                      disabled={locked || draft.id === n.id}
                      onClick={() => void act({ action: 'retryVoice', note: n.id })}
                    >
                      {t('fail.retry')}
                    </button>
                  )}
                </div>
              )}
              {n.audio && !transcribing(n) && (
                <details className="sr-audio">
                  <summary>
                    <AudioLines size={13} /> {t('sr.listen')}
                  </summary>
                  <audio controls preload="none" src={media(n.audio)} />
                </details>
              )}
              {n.text &&
                (n.choice === 'accept' ? (
                  <details>
                    <summary>{t('sr.sourceText')}</summary>
                    {n.text}
                  </details>
                ) : (
                  <p>{n.text}</p>
                ))}
              <Attachments
                note={n}
                rows={rows}
                remove={editing && !locked && !pending ? (path) => detach(n, path) : undefined}
              />
              {n.request && <small className="sr-by">{t('sr.fromAI')} · {opText(n.request)}</small>}
              {editing && !n.voice && n.op === 'ai' && (n.request || asksForPhoto(n.text) || asksForInsert(n.text)) && (
                <button
                  data-testid="sr-attach"
                  className="btn sm"
                  disabled={pending || locked}
                  onClick={() => void ((n.request ? n.request.op === 'photo' : asksForPhoto(n.text)) ? pickPhotos(n) : pickInsert(n))}
                >
                  {t((n.request ? n.request.op === 'photo' : asksForPhoto(n.text)) ? 'sr.pickPhotos' : 'sr.pick')}
                </button>
              )}
              {editing && !n.voice && n.op === 'ai' && asksToExclude(n.text) && (
                <button
                  className="btn sm"
                  disabled={pending || locked}
                  data-testid="sr-exclude-note"
                  onClick={() => {
                    pause();
                    void act({ action: 'reject' });
                  }}
                >
                  {t('sr.reject')}
                </button>
              )}
              {n.proposal && (
                <div className="sr-proposal">
                  {(n.choice !== 'original' || n.review) && (
                    <button
                      type="button"
                      className="sr-hint"
                      disabled={!editing || pending || locked}
                      title={t('sr.adjust')}
                      onClick={() => adjust(n)}
                    >
                      {t('sr.propose')} · {opText(n.proposal)}
                    </button>
                  )}
                  {editing && (
                    <div className="sr-choices">
                      {(['accept', 'original', 'both'] as const).map((choice) => (
                        <button
                          type="button"
                          data-testid={'sr-' + choice}
                          key={choice}
                          aria-pressed={choice === n.choice}
                          disabled={locked}
                          onClick={() => void act({ action: 'choice', note: n.id, choice })}
                          title={choice === 'both' ? t('sr.once') : undefined}
                        >
                          {t(choice === 'original' ? 'sr.raw' : `sr.${choice}`)}
                        </button>
                      ))}
                    </div>
                  )}
                  {n.choice === 'both' && <small>{t('sr.once')}</small>}
                </div>
              )}
              {editing && (
                <div className="sr-note-actions">
                  <button
                    className="btn ghost sm"
                    disabled={locked || pending || transcribing(n)}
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
            .slice(row.versions[0].track ? 0 : 1)
            .reverse()
            .map((v) => (
              <details key={v.path} open={!editing && v === version}>
                <summary>
                  {label(v)} · {t('sr.history')}
                </summary>
                {v.track && (
                  <div className="sr-line">
                    <audio
                      controls
                      preload="metadata"
                      data-testid="sr-track"
                      src={media(v.track.path)}
                      onPlay={() => pause()}
                    />
                    <button className="btn ghost sm" onClick={() => void window.desk.showItem(v.track!.path)}>
                      {t('sr.track')}
                    </button>
                  </div>
                )}
                {v.settings && (
                  <small>
                    {v.settings.motion &&
                      t(
                        v.settings.motion === 'push'
                          ? 'sr.push'
                          : v.settings.motion === 'pulse'
                            ? 'sr.pulse'
                            : 'sr.still',
                      )}{' '}
                    {v.settings.motion && clock(v.settings.duration)}{' '}
                    {v.settings.turns ? v.settings.turns * 90 + '°' : ''}
                  </small>
                )}
                {v.edits?.map((edit, i) => (
                  <article key={i}>
                    {v.notes?.[i].origin && (
                      <small className="sr-by">{t(modelHint(v.notes[i].origin) ? 'sr.fromAI' : 'sr.localCheck')}</small>
                    )}
                    {v.notes?.[i].scope === 'clip' && <small className="sr-by">{t('sr.whole')}</small>}
                    {v.notes?.[i].text}
                    <p>{opText(edit, v.notes?.[i].scope === 'clip')}</p>
                    <Attachments note={edit} rows={rows} />
                    {v.notes?.[i].choice === 'both' && <small>{t('sr.once')}</small>}
                    {v === version &&
                      row.state === 'done' &&
                      edit.op === 'deflicker' &&
                      v.notes?.[i].scope !== 'clip' && (
                        <button
                          className="btn sm"
                          data-testid="sr-cut-instead"
                          onClick={() => void act({ action: 'recut', cutInstead: i })}
                        >
                          {t('sr.instead')}
                        </button>
                      )}
                  </article>
                ))}
              </details>
            ))}
        </div>
        <MediaShelf
          rows={rows}
          selected={row.id}
          locked={locked}
          onSelect={select}
          enabled={editing && !locked}
          onAdd={addFromShelf}
        />
        {row.state === 'rejected' ? (
          <button
            className="btn"
            disabled={locked}
            data-testid="sr-undo-reject"
            onClick={() => void act({ action: 'undoReject' })}
          >
            {t('sr.undoReject')}
          </button>
        ) : (
          (available(row) || row.state === 'done') && (
            <button
              className="btn ghost sm sr-reject"
              data-testid="sr-reject"
              disabled={locked || pending}
              title={t('sr.excludeInfo')}
              onClick={() => {
                pause();
                void act({ action: 'reject' });
              }}
            >
              <Trash2 className="ico" />
              {t('sr.reject')}
            </button>
          )
        )}
        {available(row) ? (
          <>
            {!validLength && <small role="alert">0.1 – 60 s</small>}
            {pending && <small>{t('sr.draft')}</small>}
            {!pending && processingSpeech && !voiceError && <small>{t('sr.continueSpeech')}</small>}
            {!pending && voiceError && showHints && (
              <button className="btn ghost sm" onClick={() => setPanel('notes')}>
                {t('sr.speech')}
              </button>
            )}
            <button
              className={'btn ' + (render ? 'primary' : '')}
              data-testid="sr-submit"
              disabled={locked || pending || voiceError || !validLength}
              onClick={() => {
                pause();
                void act({
                  action: render ? 'submit' : 'keep',
                  ...(still ? { duration: Number(photoLength) } : {}),
                }).then((ok) => {
                  if (ok && still) sessionStorage.removeItem(photoKey);
                });
              }}
            >
              {t(still ? 'sr.makePhoto' : finishedCut ? (render ? 'sr.processCut' : 'sr.keepCut') : render ? 'sr.submit' : 'sr.keep')}
              <ArrowRight className="ico" />
            </button>
          </>
        ) : (
          (row.state === 'running' || row.state === 'queued') && <small>{t('sr.waiting')}</small>
        )}
      </aside>
    </>
  );
}
