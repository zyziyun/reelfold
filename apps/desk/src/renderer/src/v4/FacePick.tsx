import { useRef, useState } from 'react';
import type { ClipFile, EditOp } from '../../../shared/v04';
import { t } from '../i18n';
import { media } from './kit';

export function picturePoint(x: number, y: number, w: number, h: number, vw: number, vh: number) {
  if (Math.min(w, h, vw, vh) <= 0) return null;
  const scale = Math.min(w / vw, h / vh);
  const u = (x - w / 2) / (vw * scale) + 0.5;
  const v = (y - h / 2) / (vh * scale) + 0.5;
  return u >= 0 && u <= 1 && v >= 0 && v <= 1 ? [u, v] : null;
}

export function FacePick({
  source,
  time,
  pause,
  edit,
}: {
  source: ClipFile;
  time: number;
  pause: () => void;
  edit: (ops: EditOp[], undo: boolean) => Promise<boolean>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [mark, setMark] = useState<{ point: number[]; start: number; max: number } | null>(null);
  const [end, setEnd] = useState(0);
  const [follow,setFollow] = useState(false);
  const [style, setStyle] = useState('mosaic');
  const [note, setNote] = useState('');
  const styles = [t('fp.note'), t('fp.mosaic'), t('fp.blur'), t('fp.cat'), t('fp.dog')];
  const close = () => {
    dialog.current?.close();
    setOpen(false);
    setNote('');
    setMark(null);
  };
  return (
    <>
      <button
        className="btn sm"
        data-testid="face-pick"
        onClick={() => {
          pause();
          setOpen(true);
          dialog.current?.showModal();
        }}
      >
        {t('fp.pick')}
      </button>
      <dialog
        ref={dialog}
        onKeyDown={(e) => e.stopPropagation()}
        aria-label={t('fp.pick')}
        onCancel={(e) => {
          e.preventDefault();
          if (!busy) close();
        }}
        style={{ width: 'min(760px,90vw)', border: 'none', borderRadius: 14, padding: 20 }}
      >
        {open && (
          <div className="col" style={{ gap: 12 }}>
            <b>{t('fp.hint')}</b>
            <div style={{ position: 'relative', lineHeight: 0, alignSelf: 'center' }}>
              <video
                controls
                playsInline
                src={media(source.path, source.v)}
                data-testid="face-source"
                style={{ width: 'auto', height: 'auto', maxWidth: '100%', maxHeight: '55vh', cursor: 'crosshair' }}
                onLoadedMetadata={(e) => {
                  e.currentTarget.currentTime = Math.min(time, e.currentTarget.duration);
                }}
                onSeeking={() => setMark(null)}
                onPlay={() => setMark(null)}
                onClick={(e) => {
                  e.preventDefault();
                  const video = e.currentTarget;
                  video.pause();
                  if (video.seeking || busy || !video.readyState) return;
                  const box = video.getBoundingClientRect();
                  const point = picturePoint(e.clientX - box.left, e.clientY - box.top, box.width, box.height, video.videoWidth, video.videoHeight);
                  if (!point) return;
                  const start = video.currentTime;
                  const max = Math.floor(Math.min(video.duration, start + 120) * 1000) / 1000;
                  setMark({ point, start, max });
                  setEnd(Math.min(max, Math.round((start + 3) * 1000) / 1000));
                }}
              />
              {mark && (
                <span
                  style={{
                    position: 'absolute',
                    left: mark.point[0] * 100 + '%',
                    top: mark.point[1] * 100 + '%',
                    width: 26,
                    height: 26,
                    border: '3px solid white',
                    borderRadius: '50%',
                    boxShadow: '0 0 0 2px teal',
                    transform: 'translate(-50%,-50%)',
                    pointerEvents: 'none',
                  }}
                />
              )}
            </div>
            {mark && (
              <div className="row" style={{ flexWrap: 'wrap', gap: 10 }}>
                <span>{mark.start.toFixed(2)}s → </span>
                <input
                  aria-label={t('fp.end')}
                  type="range"
                  min={mark.start}
                  max={mark.max}
                  step="any"
                  value={end}
                  onChange={(e) => setEnd(+e.target.value)}
                />
                <label>
                  {t('fp.end')}{' '}
                  <input type="number" style={{ width: 90 }} step="0.01" value={+end.toFixed(3)} onChange={(e) => setEnd(+e.target.value)} />
                </label>
                {['callout', 'mosaic', 'blur', 'cat', 'dog'].map((v, i) => (
                  <button
                    className="btn sm"
                    type="button"
                    disabled={busy}
                    data-testid={'pick-' + v}
                    aria-pressed={style === v}
                    key={v}
                    onClick={() => setStyle(v)}
                  >
                    {style === v ? '✓ ' : ''}
                    {styles[i]}
                  </button>
                ))}
                {style === 'callout' && <label><input type="checkbox" checked={follow} onChange={e=>setFollow(e.target.checked)} /> {t('fp.follow')}</label>}
                {style === 'callout' && (
                  <input
                    data-testid="point-note"
                    aria-label={t('fp.note')}
                    placeholder={t('fp.note')}
                    maxLength={60}
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                  />
                )}
              </div>
            )}
            <div className="row" style={{ justifyContent: 'flex-end', gap: 12 }}>
              <button className="btn" disabled={busy} onClick={close}>
                {t('fp.cancel')}
              </button>
              <button
                className="btn primary"
                data-testid="face-apply"
                disabled={busy || (style === 'callout' && !note.trim()) || !mark || end - mark.start < 0.05 || end > mark.max}
                onClick={async () => {
                  if (!mark) return;
                  setBusy(true);
                  try {
                    const [arrow_x, arrow_y] = mark.point;
                    if (
                      await edit(
                        [
                          style === 'callout'
                            ? {
                                op: 'effect_add',
                                effect: 'callout-bubble',
                                start: mark.start,
                                end,
                                params: { text: note.trim(), arrow_x, arrow_y, ...(follow ? {follow:'motion'} : {}), y: arrow_y < 0.5 ? 0.75 : 0.25 },
                              }
                            : { op: 'effect_add', effect: 'privacy-sticker', start: mark.start, end, params: { point: mark.point.join(','), style } },
                        ],
                        true,
                      )
                    )
                      close();
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {style === 'callout' ? t('fp.add') : t('fp.apply')}
              </button>
            </div>
          </div>
        )}
      </dialog>
    </>
  );
}
