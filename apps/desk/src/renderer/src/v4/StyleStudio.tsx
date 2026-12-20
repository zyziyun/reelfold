import { useMemo, useRef, useState } from 'react';
import type { EditOp, OutputDoc } from '../../../shared/v04';
import { t, fmtClock } from '../i18n';
import { planStyle, styles, type Suggestion } from '../lib/stylePlan';
import './workshop.css';

const storageKey = 'desk.style.v1';
function saved() {
  try {
    const value = JSON.parse(localStorage.getItem(storageKey) || '{}');
    return { recipe: styles.find((s) => s[0] === value.name) ?? styles[0], dense: value.dense === true };
  } catch {
    return { recipe: styles[0], dense: false };
  }
}
function label(x: Suggestion) {
  return String(x.params.text || x.params.title || t('lab.zoom'));
}
export function StyleStudio({
  doc,
  pause,
  edit,
  disabled,
}: {
  doc: OutputDoc;
  pause: () => void;
  edit: (ops: EditOp[], toast: boolean) => Promise<boolean>;
  disabled: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const [{ recipe, dense }, choose] = useState(saved);
  const [heading, setHeading] = useState((doc.title ?? "").length <= 44 ? doc.title ?? "" : '');
  const [time, setTime] = useState(0);
  const [hidden, omit] = useState<number[]>([]);
  const [original, compare] = useState(false);
  const [message, notify] = useState('');
  const plan = useMemo(() => planStyle(doc, recipe, dense, heading), [doc, recipe, dense, heading]);
  const selected = plan.filter((_, i) => !hidden.includes(i));
  const active = !original && selected.find((x) => x.start <= time && time < x.end);
  function watch(at: number) {
    const v = video.current;
    if (!v) return;
    v.currentTime = at;
    void v.play().catch(() => {});
  }
  function reset() {
    video.current?.pause();
    omit([]);
    compare(false);
    notify('');
  }
  const zoom =
    active && active.effect === 'punch-in'
      ? 1 +
        (Number(active.params.scale) - 1) *
          Math.min(1, (time - active.start) / Number(active.params.in_dur), (active.end - time) / Number(active.params.out_dur))
      : 1;
  return (
    <>
      <button
        className="btn"
        data-testid="style-open"
        disabled={disabled}
        onClick={() => {
          pause();
          reset();
          dialog.current?.showModal();
          const v = video.current;
          if (v) {
            v.src = window.desk.mediaUrl(doc.files[0].path);
            v.currentTime = (plan[0]?.start ?? 0) + 0.1;
          }
        }}
      >
        {t('lab.styles')}
      </button>
      <dialog
        ref={dialog}
        onKeyDown={e=>e.stopPropagation()}
        className="style-dialog"
        aria-label={t('lab.styles')}
        onClose={() => {
          video.current?.pause();
          video.current?.removeAttribute('src');
          video.current?.load();
        }}
      >
        <div className="lab-actions">
          <b>{t('lab.styles')}</b>
          <span className="sp" />
          <button className="btn ghost" aria-label={t('lab.close')} onClick={() => dialog.current?.close()}>
            ✕
          </button>
        </div>
        <div className="style-grid">
          <div className="workshop">
            <div className="style-frame">
              <video
                controls
                ref={video}
                onError={e=>{ if(e.currentTarget.hasAttribute("src")) notify(t("sample.unavailable")); }}
                onTimeUpdate={(e) => {
                  const v = e.currentTarget;
                  const cut = doc.cuts.find((x) => v.currentTime >= x.start && v.currentTime < x.end);
                  if (cut && !v.paused) v.currentTime = cut.end;
                  if (doc.trim && v.currentTime >= doc.trim.end) v.pause();
                  setTime(v.currentTime);
                }}
                style={{ objectViewBox: zoom > 1 ? 'inset(' + (1 - 1 / zoom) * 50 + '%)' : undefined } as React.CSSProperties}
              />
              {active && active.effect !== 'punch-in' && (
                <div
                  key={active.start}
                  className={'style-caption ' + active.effect}
                  style={{ color: String(active.params.color || active.params.accent || '#fff') }}
                >
                  {label(active)}
                  {Array.isArray(active.params.items) && active.params.items.map((s, i) => <span key={i}>{String(s)}</span>)}
                </div>
              )}
            </div>
            <div className="lab-actions">
              <button className="btn" aria-pressed={original} onClick={() => compare(!original)}>
                {original ? t('ce.after') : t('ce.before')}
              </button>
              <span className="muted">{original ? t('ce.before') : t('lab.sketch')}</span>
            </div>
            <div className="style-choices">
              {styles.map((s) => (
                <button
                  key={s[0]}
                  className={'btn toggle ' + (s === recipe ? 'on' : '')}
                  aria-pressed={s === recipe}
                  onClick={() => {
                    choose({ recipe: s, dense });
                    reset();
                  }}
                >
                  <span style={{ borderBottom: '3px solid ' + s[1] }}>{t(`lab.${s[0]}`)}</span>
                </button>
              ))}
            </div>
            <input
              aria-label={t('lab.title')}
              placeholder={t('lab.title')}
              value={heading}
              maxLength={44}
              onChange={(e) => {
                setHeading(e.target.value);
                reset();
              }}
            />
            <div className="lab-actions">
              <label>
                <input
                  type="checkbox"
                  checked={dense}
                  onChange={() => {
                    choose({ recipe, dense: !dense });
                    reset();
                  }}
                />{' '}
                {t('lab.dense')}
              </label>
              <button
                className="btn ghost"
                onClick={() => {
                  try {
                    localStorage.setItem(storageKey, JSON.stringify({ name: recipe[0], dense }));
                    notify(t('lab.saved'));
                  } catch {
                    notify(t('lab.failed'));
                  }
                }}
              >
                {t('lab.save')}
              </button>
            </div>
            <span role="status">{message}</span>
          </div>
          <div className="workshop">
            <strong>{t('lab.choose')}</strong>
            {!plan.length && <span>{t('lab.empty')}</span>}
            {plan.map((x, i) => (
              <div key={i} className="lab-line">
                <input
                  type="checkbox"
                  aria-label={label(x)}
                  checked={!hidden.includes(i)}
                  onChange={() => omit(hidden.includes(i) ? hidden.filter((j) => j !== i) : [...hidden, i])}
                />
                <button
                  className="btn ghost"
                  onClick={() => {
                    compare(false);
                    watch(x.start);
                  }}
                >
                  ▷ {fmtClock(x.start, true)} · {x.effect === 'explanation-card' ? t('lab.diagram') : label(x)}
                  {Array.isArray(x.params.items) && <small>{x.params.items.join(' / ')}</small>}
                </button>
              </div>
            ))}
          </div>
        </div>
        <div className="lab-actions">
          <span className="sp" />
          <button className="btn" onClick={() => dialog.current?.close()}>
            {t('lab.close')}
          </button>
          <button
            className="btn primary"
            data-testid="style-apply"
            disabled={disabled || !selected.length}
            onClick={async () => {
              video.current?.pause();
              if (await edit(selected, true)) dialog.current?.close();
              else notify(t('lab.failed'));
            }}
          >
            {t('lab.apply')} · {selected.length}
          </button>
        </div>
      </dialog>
    </>
  );
}
