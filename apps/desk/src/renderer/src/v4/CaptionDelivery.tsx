import { useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type { CaptionDeliveryInfo } from '../../../shared/engineClient';
import type { OutputDoc } from '../../../shared/v04';
import { t } from '../i18n';
import { useEngine } from '../lib/engine';

type Props = { pause: () => void; doc: Pick<OutputDoc, 'item' | 'id' | 'engine' | 'output_id' | 'captions'>; disabled?: boolean };

export function CaptionDelivery({ doc, disabled, pause }: Props) {
  const { client } = useEngine();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [info, setInfo] = useState<CaptionDeliveryInfo>();
  const [failed, setFailed] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const el = dialog.current;
    if (!open || !el) return;
    el.showModal();
    return () => el.close();
  }, [open]);
  // Saving replaces the focused button. Keep shortcuts inside the dialog even then.
  useLayoutEffect(() => {
    const el = dialog.current;
    if (el?.open && (busy || !el.contains(document.activeElement))) el.focus();
  }, [open, busy, info]);
  if (!client || doc.engine !== 'real' || !doc.output_id || !doc.captions.some(c => !c.removed)) return null;

  async function checkOrSave(sourceOnly?: boolean) {
    if (!client || busy) return;
    setBusy(true);
    setFailed(false);
    try {
      if (sourceOnly === undefined) {
        pause();
        setInfo(undefined);
        setOpen(true);
        setInfo(await client.captionDelivery(doc.item, doc.id));
      } else if (info) {
        const directory = await window.desk.exportFolder();
        if (!directory) return;
        setInfo(await client.captionDelivery(doc.item, doc.id, { directory, revision: info.revision, sourceOnly }));
      }
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  const missing = info?.gaps.length ?? 0;
  const hasTranslation = info?.bilingual && missing < info.total;
  const close = () => { if (!busy) setOpen(false); };
  return <>
    <button className="btn ghost sm" data-testid="caption-delivery" disabled={disabled || busy}
      onClick={() => void checkOrSave()}>{t('ci.exportSubs')}</button>
    {open && createPortal(<dialog className="modal" aria-label={t('ci.exportSubs')} ref={dialog}
      style={{ margin: 'auto', color: 'var(--text)' }}
      onKeyDown={e => e.stopPropagation()}
      onClose={e => { if (!e.currentTarget.open) setOpen(false); }}
      onCancel={e => { e.preventDefault(); close(); }}
      onClick={e => {
        if (e.target !== e.currentTarget) return;
        const r = e.currentTarget.getBoundingClientRect();
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) close();
      }}>
      <h3 style={{ margin: 0 }}>{t('ci.exportSubs')}</h3>
      <div className="col" style={{ gap: 12 }} data-testid="caption-delivery-dialog">
        {info?.files?.length ? <>
          <strong role="status">{t('ci.subsSaved', { n: info.files.length })}</strong>
          <div className="muted" style={{ overflowWrap: 'anywhere' }}>
            {info.files.map(file => <div key={file}>{file.split(/[\\/]/).pop()}</div>)}
          </div>
          <button className="btn primary" onClick={() => void window.desk.showItem(info.files![0]).catch(() => setFailed(true))}>
            {t('ci.showSubs')}
          </button>
        </> : info ? <>
          {info.changed && <strong role="alert">{t('ci.subsChanged')}</strong>}
          {info.total ? <>
            <span>{t('ci.subsSummary', { n: info.total })}</span>
            {missing > 0 && <div role="status" data-testid="caption-gaps">
              <strong>{t('ci.subsGaps', { n: missing, total: info.total })}</strong>
              <p>{t(hasTranslation ? 'ci.subsPartial' : 'ci.subsNone')}</p>
              <div className="muted" style={{ maxHeight: '20vh', overflow: 'auto' }}>{info.gaps.join(' · ')}</div>
            </div>}
            {!!info.samples.length && !busy && <CaptionCheck key={info.revision} info={info}
              load={i => client.captionSample(doc.item, doc.id, info.revision, i)} />}
            {hasTranslation && <button className="btn primary" disabled={busy || disabled} data-testid="caption-save-all"
              onClick={() => void checkOrSave(false)}>{t(missing ? 'ci.savePartial' : 'ci.saveBoth')}</button>}
            <button className={hasTranslation ? 'btn' : 'btn primary'} disabled={busy || disabled} data-testid="caption-save-source"
              onClick={() => void checkOrSave(true)}>{t('ci.saveSource')}</button>
          </> : <span>{t('ci.capsNone')}</span>}
        </> : null}
        {busy && <span role="status">{t('c.loading')}</span>}
        {failed && <span role="alert">{t('ci.subsError')}</span>}
        <button className="btn ghost" disabled={busy} onClick={close}>{t('c.close')}</button>
      </div>
    </dialog>, document.body)}
  </>;
}

function CaptionCheck({ info, load }: {
  info: CaptionDeliveryInfo;
  load: (index: number) => Promise<{ rate: number; pcm: string }>;
}) {
  const [listening, listen] = useState<number>();
  const [error, fail] = useState(false);
  const active = useRef<AudioContext | null>(null);

  function stop() {
    const context = active.current;
    active.current = null;
    if (context) void context.close();
  }
  useLayoutEffect(() => stop, []);

  async function toggle(i?: number) {
    stop();
    listen(undefined);
    fail(false);
    if (i === undefined || i === listening) return;
    listen(i);
    let context: AudioContext | undefined;
    try {
      context = new AudioContext();
      active.current = context;
      const { rate, pcm } = await load(i);
      if (context !== active.current) return;
      const data = new Float32Array(Uint8Array.from(atob(pcm), c => c.charCodeAt(0)).buffer);
      const source = context.createBufferSource();
      source.buffer = context.createBuffer(1, data.length, rate);
      source.buffer.copyToChannel(data, 0);
      source.connect(context.destination);
      source.onended = () => {
        if (context === active.current) { stop(); listen(undefined); }
      };
      source.start();
    } catch {
      if (context && context !== active.current) return;
      stop();
      listen(undefined);
      fail(true);
    }
  }

  return <details onToggle={e => { if (!e.currentTarget.open) void toggle(); }}
    data-testid="caption-check" style={{ overflowWrap: 'anywhere' }}>
    <summary className="link" style={{ cursor: 'pointer' }}>{t('ci.checkSubs')}</summary>
    <p className="muted">{t('ci.checkHint')}</p>
    {info.samples.map((sample, i) => <div key={i} style={{ display: 'flex', gap: 12, marginBlock: 10 }}>
      <div style={{ flex: 1 }}>
        <small className="muted">{sample.at}</small>
        <div>{sample.text}</div>
        {info.bilingual && <div className="muted">{sample.alt || t('ci.checkGap')}</div>}
      </div>
      <button type="button" className="btn sm" style={{ alignSelf: 'center' }}
        data-testid="caption-audition" aria-pressed={i === listening} onClick={() => void toggle(i)}>
        {t(i === listening ? 'terms.stop' : 'ci.checkListen')}
      </button>
    </div>)}
    {error && <div role="alert">{t('terms.noAudio')}</div>}
  </details>;
}
