import { FindClips, type FindProps } from './SourceReview.find';
import { LevelGrip } from './SourceReview.drag';
import { ReviewSplit } from './SourceReview.split';
import { memo, useEffect, useRef, useState } from 'react';
import { ChevronDown, ChevronUp, Film, Plus, Image as PhotoIcon, X } from 'lucide-react';
import type { ReviewBatch, ReviewRow, ReviewVersion, SourceNote } from '../../../shared/sourceReview';
import { fmtClock, t } from '../i18n';
import { Thumb, media } from './kit';

export const fileName = (path: string) => path.split(/[\\/]/).pop() || path;
export const dragType = 'application/x-reelfold-review-id';
export const finished = (batch: ReviewBatch) => batch.rows.every((r) => r.state === 'done' || r.state === 'rejected');

const visiblePosters = new WeakMap<Element, (visible: boolean) => void>();
let observer: IntersectionObserver | undefined;

export const Poster = memo(function Poster({ item, className }: { item: ReviewVersion; className?: string }) {
  // A shared observer avoids a separate browser callback queue per clip.
  const box = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const element = box.current!;
    visiblePosters.set(element, setVisible);
    observer ??= new IntersectionObserver((entries) => {
      for (const entry of entries) visiblePosters.get(entry.target)?.(entry.isIntersecting);
    }, { rootMargin: '60px' });
    observer.observe(element);
    return () => {
      visiblePosters.delete(element);
      observer?.unobserve(element);
    };
  }, []);
  return (
    <div ref={box} className={'sr-thumb ' + (className ?? '')}>
      {visible && <Thumb src={item.poster} video={item.poster ? null : item.path} ratio="4/3" v={item.stamp ?? item.path} />}
    </div>
  );
}, (a, b) => a.item.path === b.item.path && a.item.stamp === b.item.stamp && a.item.poster === b.item.poster && a.className === b.className);

export const MediaShelf = memo(function MediaShelf({
  rows,
  enabled, batches, batch, notes, onListen, session,
  selected,
  locked,
  onSelect,
  onAdd,
}: FindProps & {
  rows: ReviewRow[];
  selected: string;
  onSelect: (id: string) => void;
}) {
  const [finding, find] = useState(session.open ?? false);
  useEffect(() => { session.open = finding; }, [finding, session]);
  const [closed, setClosed] = useState(() => localStorage.getItem('sr-shelf') === 'closed');
  const filterKey = 'sr-filter-' + rows[0].id;
  const [filter, setFilter] = useState(() => sessionStorage.getItem(filterKey) ?? 'all');
  const grid = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = grid.current;
    const active = box?.querySelector<HTMLElement>('[aria-current=true]');
    if (!box || !active) return;
    const delta = active.getBoundingClientRect().top - box.getBoundingClientRect().top;
    if (delta < 0 || delta + active.clientHeight > box.clientHeight) box.scrollTop += delta;
  }, [selected, closed, filter, finding]);
  const items = rows.filter((r) => r.state !== 'rejected');
  const pictures = items.filter((r) => r.versions[0].kind === 'photo').length;
  return (
    <section className="sr-shelf" data-closed={closed} data-find={finding}>
      {!closed && <ReviewSplit panel="shelf" />}
      <button
        className="sr-shelf-toggle"
        data-testid="sr-shelf"
        aria-expanded={!closed}
        onClick={() => {
          localStorage.setItem('sr-shelf', closed ? 'open' : 'closed');
          setClosed(!closed);
        }}
      >
        <b>
          {t('sr.library')} · {items.length}
        </b>
        {closed ? <ChevronUp className="ico" /> : <ChevronDown className="ico" />}
      </button>
      {!closed && (
        <>
          <div className="sr-choices">
            {(['all', 'pictures', 'movies'] as const).map((f) => (
              <button
                key={f}
                data-testid={'sr-filter-' + f}
                aria-pressed={!finding && filter === f}
                onClick={() => {
                  find(false);
                  setFilter(f);
                  sessionStorage.setItem(filterKey, f);
                }}
              >
                {t(`sr.${f}`)} {f === 'all' ? '' : f === 'pictures' ? pictures : items.length - pictures}
              </button>
            ))}
            <button data-testid="sr-find" aria-pressed={finding} onClick={() => find(!finding)}>{t('sr.find')}</button>
          </div>
          {finding ? <FindClips {...{ session, batches, batch, enabled, locked, notes, onAdd, onListen }} /> : <>
          {enabled && <small>{t('sr.drag')}</small>}
          <div ref={grid} className="sr-tiles">
            {items.map((r) => {
              const v = r.versions[0],
                photo = v.kind === 'photo';
              if (filter !== 'all' && photo !== (filter === 'pictures')) return null;
              return (
                <div className="sr-tile" key={r.id}>
                  <button
                    aria-current={r.id === selected}
                    draggable={enabled && !locked}
                    disabled={locked}
                    data-testid="sr-asset"
                    data-kind={photo ? 'photo' : 'video'}
                    title={fileName(v.path)}
                    aria-label={fileName(v.path)}
                    onDragStart={(e) => {
                      e.dataTransfer.effectAllowed = 'copy';
                      e.dataTransfer.setData(dragType, r.id);
                    }}
                    onClick={() => onSelect(r.id)}
                  >
                    <Poster item={v} />
                    <span>
                      {photo ? (
                        <PhotoIcon size={12} />
                      ) : (
                        <>
                          <Film size={11} />
                          {fmtClock(v.duration, v.duration < 1)}
                        </>
                      )}
                    </span>
                  </button>
                  {enabled && (
                    <button
                      className="sr-tile-add"
                      disabled={locked}
                      data-testid="sr-add-here"
                      title={t('sr.addHere')}
                      aria-label={t('sr.addHere') + ' ' + fileName(v.path)}
                      onClick={() => onAdd(v)}
                    >
                      <Plus size={14} />
                    </button>
                  )}
                </div>
              );
            })}
          </div>
          </>}
        </>
      )}
    </section>
  );
});

export function Attachments({
  note,
  rows,
  remove,
}: {
  note: Partial<SourceNote>;
  rows: ReviewRow[];
  remove?: (path: string) => void;
}) {
  const items = note.photos ?? (note.clip ? [note.clip] : []);
  if (!items.length) return null;
  return (
    <div className="sr-attached">
      {items.map(({ path }, i) => {
        const item = rows.find((r) => r.versions[0].path === path)?.versions[0];
        return (
          <div key={path + i} title={fileName(path)} data-testid="sr-attached">
            {item ? <Poster item={item} /> : <small>{fileName(path)}</small>}
            {remove && (
              <button aria-label={t('sr.detach') + ' ' + fileName(path)} onClick={() => remove(path)}>
                <X size={12} />
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function ArchiveBatches({
  batches,
  current,
  busy,
  act,
}: {
  batches: ReviewBatch[];
  current: string;
  busy: boolean;
  act: (v: Record<string, unknown>) => Promise<boolean>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [ids, setIds] = useState<string[]>([]);
  const [again, setAgain] = useState(true);
  const [packing, setPacking] = useState(false);
  const groups = batches.filter(finished);
  if (!groups.length) return null;
  const kept = (batch: ReviewBatch) => batch.rows.filter((r) => r.state === 'done').length;
  const count = groups.filter((b) => ids.includes(b.id)).reduce((n, b) => n + kept(b), 0);
  async function pack() {
    const directory = await window.desk.exportFolder();
    if (!directory) return;
    setPacking(true);
    try {
      await act({ action: 'archive', batches: ids, directory, continue: again && count > 0 });
    } finally {
      setPacking(false);
      dialog.current?.close();
    }
  }
  return (
    <>
      <button
        className="btn sm"
        data-testid="sr-archive"
        disabled={busy}
        onClick={() => {
          setIds([groups.find((b) => b.id === current)?.id ?? groups[0].id]);
          dialog.current?.showModal();
        }}
      >
        {t('sr.archive')}
      </button>
      <dialog
        className="sr-archive"
        ref={dialog}
        onCancel={(e) => {
          if (packing) e.preventDefault();
        }}
      >
        <h2>{t('sr.archive')}</h2>
        <p>{t('sr.archiveInfo')}</p>
        <div className="sr-archives">
          {groups.map((b) => (
            <label key={b.id}>
              <input
                type="checkbox"
                checked={ids.includes(b.id)}
                disabled={packing}
                data-testid="sr-pack-batch"
                onChange={(e) => setIds(e.target.checked ? [...ids, b.id] : ids.filter((id) => id !== b.id))}
              />
              <span>
                {t('sr.batchNo', { n: batches.length - batches.indexOf(b) })} · {fileName(b.rows[0].versions[0].path)}
                <small>
                  {t('sr.chosen')} {kept(b)} · {t('sr.rejected')} {b.rows.length - kept(b)}
                </small>
              </span>
            </label>
          ))}
        </div>
        <label>
          <input
            type="checkbox"
            checked={again && count > 0}
            disabled={packing || !count}
            onChange={(e) => setAgain(e.target.checked)}
          />
          {t('sr.continueBatch')} · {count}
        </label>
        {packing ? (
          <p role="status">{t('sr.packing')}</p>
        ) : (
          <div className="sr-line">
            <span className="sp" />
            <button className="btn" onClick={() => dialog.current?.close()}>
              {t('sr.cancel')}
            </button>
            <button
              className="btn primary"
              data-testid="sr-pack"
              disabled={!ids.length || busy}
              onClick={() => void pack()}
            >
              {t('sr.pack')}
            </button>
          </div>
        )}
      </dialog>
    </>
  );
}

// Preview only. The renderer applies the full-resolution crop and colour transforms.
function photoPreview(edits: Partial<SourceNote>[], aspect: number) {
  const transforms: string[] = [];
  const filters: string[] = [];
  for (const { op, value = 0, side } of edits) {
    if (op === 'crop') {
      const zoom = 100 / (100 - Math.min(60, value));
      const d = 50 * (zoom - 1);
      const x = side === 'left' ? -d : side === 'right' ? d : 0;
      const y = side === 'top' ? -d : side === 'bottom' ? d : 0;
      transforms.push(`translate(${x}%, ${y}%) scale(${zoom})`);
    } else if (op === 'level') {
      const angle = Math.abs(value * Math.PI / 180);
      transforms.unshift(`rotate(${value}deg) scale(${Math.cos(angle)+Math.max(aspect,1/aspect)*Math.sin(angle)})`);
    } else if (op === 'warm') filters.push('sepia(.23)');
    else if (op === 'cool') filters.push('sepia(.18) hue-rotate(160deg)');
    else if (op === 'mono') filters.push('grayscale(1)');
    else if (op === 'brightness') filters.push(`brightness(${1+value/100})`);
    else if (op === 'highlights') filters.push(`contrast(${1-value/500}) brightness(${1-value/800})`);
  }
  return {transform: transforms.join(' '), filter: filters.join(' ')};
}

export function PhotoPlayer({
  level,
  edits,
  text,
  setText,
  item,
  turns,
  disabled,
  act,
}: {
  level?: { value: number; change: (value: number) => void };
  edits: Partial<SourceNote>[];
  text: string;
  setText: (value: string) => void;
  item: ReviewVersion;
  turns: number;
  disabled: boolean;
  act: (v: Record<string, unknown>) => Promise<boolean>;
}) {
  const [replay, setReplay] = useState(0);
  const duration = Number(text);
  const valid = duration >= 0.1 && duration <= 60;
  const ratio = (item.width ?? 1) / (item.height ?? 1);
  const aspect = turns % 2 ? 1 / ratio : ratio;
  const inset = edits.find((e) => e.op === 'insert' && e.clip);
  const start = inset?.trimIn ?? 0;
  const end = Math.min(inset?.trimOut ?? Infinity, start + (valid ? duration : item.duration));
  return (
    <>
      <div className="sr-screen sr-still" data-portrait={aspect < 1}>
        <div style={{ aspectRatio: String(aspect), width: 'min(100cqw,' + 100 * aspect + 'cqh)' }}>
          <div className="sr-center" style={photoPreview(edits, aspect)}>
          <img
            key={replay + '-' + text + '-' + item.motion + '-' + turns}
            data-testid="sr-photo"
            src={media(item.poster)}
            alt={fileName(item.path)}
            data-motion={item.motion}
            style={{
              animationDuration: (valid ? duration : item.duration) + 's',
              rotate: turns * 90 + 'deg',
              width: (turns % 2 ? ratio * 100 : 100) + '%',
              height: (turns % 2 ? aspect * 100 : 100) + '%',
            }}
          />
          </div>
          {level && <LevelGrip {...level} />}
          {inset?.clip && <video
            data-testid="sr-video-inset"
            key={[replay, start, end, inset.clip.path].join('-')}
            src={media(inset.clip.path)}
            muted autoPlay playsInline
            onLoadedMetadata={(event) => { event.currentTarget.currentTime = start; }}
            onTimeUpdate={({currentTarget: v}) => { if (v.currentTime >= end) {v.pause(); v.style.visibility = 'hidden';} }}
            style={{position:'absolute', width:'42%',height:'72%', top:'14%',
              left: inset.side === 'left' ? '5%' : inset.side === 'center' ? '29%' : '53%',
              objectPosition: inset.side ?? 'right'}}
          />}
        </div>
      </div>
      <div className="sr-line sr-photo-options">
        <label>
          {t('sr.length')}{' '}
          <input
            type="number"
            disabled={disabled}
            min={0.1}
            max={60}
            step=".1"
            value={text}
            data-testid="sr-photo-length"
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') e.currentTarget.blur();
            }}
          />
        </label>
        <select
          aria-label={t('sr.motion')}
          data-testid="sr-photo-motion"
          disabled={disabled}
          value={item.motion}
          onChange={(e) => void act({ action: 'configure', motion: e.target.value })}
        >
          {(['still', 'push', 'pulse'] as const).map((m) => (
            <option key={m} value={m}>
              {t(`sr.${m}`)}
            </option>
          ))}
        </select>
        <button className="btn sm" onClick={() => setReplay(replay + 1)}>
          {t('sr.preview')}
        </button>
      </div>
    </>
  );
}
