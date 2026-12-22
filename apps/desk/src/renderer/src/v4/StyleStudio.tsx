import { ReferenceStudy } from './ReferenceStudy';
import { useCreateEnabled } from '../create/flag';
import { useEngine } from '../lib/engine';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { EditOp, OutputDoc } from '../../../shared/v04';
import { t, fmtClock } from '../i18n';
import { planStyle, styles, usableCues, type Visual, type Suggestion } from '../lib/stylePlan';
import './workshop.css';

const storageKey = 'desk.style.v1';
function saved() {
  try {
    const value = JSON.parse(localStorage.getItem(storageKey) || '{}');
    return {
      recipe: styles.find((s) => s[0] === value.name) ?? styles[0],
      dense: value.dense === true,
    };
  } catch {
    return { recipe: styles[0], dense: false };
  }
}
function label(x: Suggestion) {
  return String(x.params.text || x.params.title || t('lab.zoom'));
}
export function StyleStudio({
  item,
  clip,
  doc,
  pause,
  edit,
  disabled,
}: {
  item: string;
  clip: string;
  doc: OutputDoc;
  pause: () => void;
  edit: (ops: EditOp[], toast: boolean) => Promise<boolean>;
  disabled: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const [pace,setPace] = useState<number>();
  const [study, setStudy] = useState(false);
  const createOn = useCreateEnabled();
  const [{ recipe, dense }, choose] = useState(saved);
  const [heading, setHeading] = useState((doc.title ?? '').length <= 44 ? (doc.title ?? '') : '');
  const [time, setTime] = useState(0);
  const [hidden, omit] = useState<number[]>([]);
  const [original, compare] = useState(false);
  const [message, notify] = useState('');
  const { client } = useEngine();
  const [files, pick] = useState<string[]>([]);
  const [busy, loading] = useState(false);
  const request = useRef<AbortController | null>(null);
  const cues = useMemo(() => usableCues(doc), [doc]);
  const signature = JSON.stringify(cues);
  const [result, show] = useState<{
    signature: string;
    effects: Visual[];
    names: Record<string, string>;
    proof?: {status:string; changes:{index:number;before:string;after:string;start:number}[]} | null;
  }>({ signature: '', effects: [], names: {} });
  const proof = result.signature === signature ? result.proof : null;
  const adjusted = useMemo(() => {
    if (!proof?.changes.length) return doc;
    const corrections = new Map(proof.changes.map(c => [c.index,c]));
    const captions = cues.map((cue, i) => {
      const c = corrections.get(i);
      return {id: String(i), ...cue, text: c ? cue.text.replace(c.before, () => c.after) : cue.text};
    });
    return {...doc,captions};
  }, [doc,cues,proof]);
  const plan = useMemo(
    () => planStyle(adjusted, recipe, dense, heading, result.signature === signature ? result.effects : [], pace),
    [adjusted, recipe, dense, heading, result, signature, pace],
  );
  function cancel() {
    request.current?.abort();
    request.current = null;
    loading(false);
  }
  useEffect(() => () => request.current?.abort(), []);
  async function analyze(paths: string[], ai: boolean) {
    if (!client) return;
    cancel();
    reset();
    const ctrl = new AbortController();
    request.current = ctrl;
    loading(true);
    try {
      const data = await client.stylePlan(item, clip, paths, cues, ai, ctrl.signal);
      if (ctrl.signal.aborted) return;
      show({ ...data, signature });
      const available = planStyle(doc, recipe, dense, heading, data.effects, pace);
      const first = data.effects.find((v) => available.some((x) => x.params === v.params));
      if (!first) {
        notify(t('lab.miss'));
        return;
      }
      watch(first.start);
    } catch {
      if (!ctrl.signal.aborted) notify(t('lab.analysisError'));
    } finally {
      if (!ctrl.signal.aborted) loading(false);
    }
  }
  const describe = (x: Suggestion) => String(result.names[String(x.params.file)] || x.params.label || x.params.name || label(x));
  const [playing, setPlaying] = useState(false);
  const overlay = useRef<HTMLVideoElement>(null);
  const selected = plan.filter((_, i) => !hidden.includes(i));
  const active = !original && selected.find((x) => x.start <= time && time < x.end);
  const asset = active && active.effect === 'media-insert' ? String(active.params.file) : '';
  useEffect(() => {
    const v = overlay.current;
    if (!v || !active) return;
    const pos = Number(active.params.offset ?? 0) + time - active.start;
    if (Math.abs(v.currentTime - pos) > 0.18 || !playing) v.currentTime = pos;
    if (!playing) v.pause();
    else if (v.paused) void v.play().catch(() => {});
  }, [time, active, playing]);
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
        onKeyDown={(e) => e.stopPropagation()}
        className="style-dialog"
        aria-label={t('lab.styles')}
        onClose={() => {
          cancel();
          setPlaying(false);
          setTime(0);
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
                onPlay={() => setPlaying(true)}
                onPause={() => setPlaying(false)}
                controls
                ref={video}
                onError={(e) => {
                  if (e.currentTarget.hasAttribute('src')) notify(t('sample.unavailable'));
                }}
                onTimeUpdate={(e) => {
                  const v = e.currentTarget;
                  const cut = doc.cuts.find((x) => v.currentTime >= x.start && v.currentTime < x.end);
                  if (cut && !v.paused) v.currentTime = cut.end;
                  if (doc.trim && v.currentTime >= doc.trim.end) v.pause();
                  setTime(v.currentTime);
                }}
                style={
                  {
                    objectViewBox: zoom > 1 ? 'inset(' + (1 - 1 / zoom) * 50 + '%)' : undefined,
                  } as React.CSSProperties
                }
              />
              {asset &&
                active &&
                (/\.png$/i.test(asset) ? (
                  <img alt={describe(active)} className="style-insert" src={window.desk.mediaUrl(asset)} />
                ) : (
                  <video
                    key={asset}
                    muted
                    playsInline
                    ref={overlay}
                    className="style-insert"
                    onError={() => notify(t('lab.analysisError'))}
                    src={window.desk.mediaUrl(asset)}
                  />
                ))}
              {active && !asset && active.effect !== 'punch-in' && (
                <div
                  key={active.start}
                  className={'style-caption ' + active.effect}
                  style={{
                    color: String(active.params.color || active.params.accent || 'var(--white-a12)'),
                  }}
                >
                  {describe(active)}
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
            {createOn && <button className="btn sm" data-testid="style-reference" onClick={()=>setStudy(true)}>{t('flow.reference')}</button>}
            {study && <ReferenceStudy scope={JSON.stringify([item,clip])} close={()=>setStudy(false)} onUse={(recipe,median)=>{
              setPace(median);
              choose({ recipe, dense: median < 2.5 });
              reset();
            }} />}
            {pace != null && <button className="btn sm" onClick={()=>{setPace(undefined);reset();}}>
              {t('flow.reference')} · {pace.toFixed(2)}s ×
            </button>}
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
          </div>
          <div className="workshop">
            <strong>{t('lab.visuals')}</strong>
            <span className="muted">{t(cues.length ? 'lab.local' : 'lab.noSpeech')}</span>
            {cues.length > 0 && (
              <>
                <div className="lab-actions">
                  <button
                    className="btn"
                    data-testid="style-files"
                    disabled={busy || !client}
                    onClick={async () => {
                      const got = await window.desk.openFiles('any');
                      if (!got.length) return;
                      if (got.length > 12) {
                        notify(t('lab.local'));
                        return;
                      }
                      pick(got);
                      show({ signature: '', effects: [], names: {} });
                      await analyze(got, false);
                    }}
                  >
                    {t('lab.files')} {files.length || ''}
                  </button>
                  {!!files.length && (
                    <button
                      className="btn ghost"
                      disabled={busy}
                      onClick={() => {
                        reset();
                        pick([]);
                        show({ signature: '', effects: [], names: {} });
                      }}
                    >
                      {t('lab.clear')}
                    </button>
                  )}
                </div>
                {files.length > 0 && <small data-content="true">{files.map((f) => f.split(/[\\/]/).pop()).join(' · ')}</small>}
                <span className="muted">{t('lab.share')}</span>
                <button className="btn" data-testid="style-ai" disabled={!client || busy} onClick={() => void analyze(files, true)}>
                  {t('lab.analyze')}
                </button>
                {busy && (
                  <span role="status">
                    <progress /> {t('lab.working')}
                  </span>
                )}
              </>
            )}
            {proof && !busy && (
              <div role="status" data-testid="style-proof">
                <small>{proof.status === 'checked' ? t('lab.checked') : t('lab.noAudio')}</small>
                {proof.changes.map(c => (
                  <button key={c.index} className="btn sm ghost" onClick={() => watch(c.start)}>
                    ▷ {fmtClock(c.start, true)} · {c.before} → {c.after}
                  </button>
                ))}
              </div>
            )}
            <span role="status">{message}</span>
            <strong>{t('lab.choose')}</strong>
            {!plan.length && <span>{t('lab.empty')}</span>}
            {plan.map((x, i) => (
              <div key={i} className="lab-line">
                <input
                  type="checkbox"
                  aria-label={describe(x)}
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
                  ▷ {fmtClock(x.start, true)} · {x.effect === 'explanation-card' ? t('lab.diagram') : describe(x)}
                  {x.effect === 'media-insert' && (
                    <small data-content="true">{cues.find((c) => c.end > x.start && c.start < x.end)?.text}</small>
                  )}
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
            disabled={disabled || busy || !selected.length}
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
