import { Clapperboard } from 'lucide-react';
import { createPortal } from 'react-dom';
import { useEffect, useRef, useState } from 'react';
import { t, fmtClock } from '../i18n';
import { styles, type Recipe } from '../lib/stylePlan';
import { sampleRhythm } from '../lib/reference';

export function ReferenceStudy({ scope, onUse, close }: {
  scope: string;
  onUse: (recipe: Recipe, median: number) => void;
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const movie = useRef<HTMLVideoElement>(null);
  const src = useRef('');
  const controller = useRef<AbortController | null>(null);
  const key = 'desk.references.v1.' + scope;
  const [notes,setNotes] = useState(() => {
    try { return localStorage.getItem(key) ?? ''; } catch { return ''; }
  });
  const [saveError, setSaveError] = useState(false);
  const [error, setError] = useState(false);
  const [ready, setReady] = useState(false);
  const [percent, setPercent] = useState<number|null>(null);
  const [result,setResult] = useState<Awaited<ReturnType<typeof sampleRhythm>> | null>(null);
  const [look,setLook] = useState<Recipe>(styles[3]);
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => {
      controller.current?.abort();
      if (src.current) URL.revokeObjectURL(src.current);
      el.close();
    };
  }, []);
  const analyze = async () => {
    const v = movie.current;
    if (!v || !ready) return;
    const ac = new AbortController();
    controller.current = ac;
    const start = v.currentTime;
    v.pause();
    setError(false);
    setPercent(0);
    try {
      const r = await sampleRhythm(v, ac.signal, setPercent);
      if (ac.signal.aborted) return;
      setResult(r);
      if (r.cuts.length) setLook(r.median < 1.8 ? styles[1] : r.median > 4 ? styles[5] : styles[3]);
    } catch {
      if (!ac.signal.aborted) setError(true);
    } finally {
      if (!ac.signal.aborted) {
        setPercent(null);
        v.currentTime = start;
      }
    }
  };
  return createPortal(<dialog ref={dialog} className="flow-study" aria-label={t('flow.reference')} onCancel={close}
    onDragOver={e=>e.stopPropagation()} onDrop={e=>e.stopPropagation()} onKeyDown={e=>e.stopPropagation()}>
    <header className="row"><h2 className="sp">{t('flow.reference')}</h2><button className="btn" onClick={close}>{t('c.close')}</button></header>
    <p>{t('flow.local')}</p>
    <input type="file" accept="video/*" aria-label={t('flow.reference')} data-testid="ref-file" disabled={percent != null}
      onChange={e => {
        const file = e.target.files?.[0];
        if (!file || !movie.current) return;
        setReady(false); setError(false); setResult(null);
        if (src.current) URL.revokeObjectURL(src.current);
        movie.current.src = src.current = URL.createObjectURL(file);
      }} />
    <video ref={movie} controls={percent == null} hidden={!ready} onError={()=>setError(true)}
      onLoadedData={() => setReady(true)} playsInline />
    {error && <p role="alert">{t('player.cantPlay')}</p>}
    <button className="btn" data-testid="ref-analyze" disabled={!ready || percent != null} onClick={()=>void analyze()}>
      {t('flow.analyze')} {percent == null ? '' : percent+'%'}
    </button>
    {result && <section data-testid="ref-results">
      <p role="status">{result.cuts.length ? t('flow.timing',{ n:result.cuts.length, duration:result.duration.toFixed(1),median:result.median.toFixed(2) }) : t('flow.noCuts')}</p>
      <div className="flow-edges">{result.cuts.map(x=><button className="btn sm" key={x} onClick={()=>{
        if (movie.current) { movie.current.pause(); movie.current.currentTime = x; }
      }}>{fmtClock(x,true)}</button>)}</div>
      {result.cuts.length > 0 && <div className="row">
        <select className="inp" aria-label={t('flow.look')} value={look[0]} onChange={e=>setLook(styles.find(s=>s[0] === e.target.value)!)}>
          {styles.map(s=><option key={s[0]} value={s[0]}>{t(`lab.${s[0]}`)}</option>)}
        </select>
        <button className="btn primary" data-testid="ref-use" disabled={percent != null} onClick={()=>{onUse(look,result.median);close();}}>{t('flow.brief')}</button>
      </div>}
    </section>}
    <label>{t('flow.notes')}<textarea className="inp" rows={3} placeholder={t('flow.memo')} maxLength={4500} value={notes}
      onChange={e=>{setNotes(e.target.value);try{localStorage.setItem(key,e.target.value);setSaveError(false);}catch{setSaveError(true);}}} /></label>
    {saveError && <p role="alert">{t('flow.readOnly')}</p>}
  </dialog>, document.body);
}

export function ReferenceButton({ update }: {update: (f:(previous:string)=>string)=>void}) {
  const [open,setOpen] = useState(false);
  return <>
    <button className="btn ghost sm" aria-label={t('flow.reference')} data-tip={t('flow.reference')}
      data-testid="composer-reference" onClick={()=>setOpen(true)}>
      <Clapperboard className="ico" /><span className="ref-label">{t('flow.reference')}</span>
    </button>
    {open && <ReferenceStudy scope="composer" close={()=>setOpen(false)} onUse={(style,median) => {
      const direction = t('flow.direction', { style:t(`lab.${style[0]}`), n:median.toFixed(2) });
      update(prev => [prev.trim(), direction].filter(Boolean).join('\n'));
    }} />}
  </>;
}
