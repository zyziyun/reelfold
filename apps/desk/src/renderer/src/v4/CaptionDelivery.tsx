import { useState } from 'react';
import { createPortal } from 'react-dom';
import type { CaptionDeliveryInfo } from '../../../shared/engineClient';
import type { OutputDoc } from '../../../shared/v04';
import { Modal } from '../components/ui';
import { t } from '../i18n';
import { useEngine } from '../lib/engine';

type Props = { doc: Pick<OutputDoc, 'item' | 'id' | 'engine' | 'output_id' | 'captions'>; disabled?: boolean };

export function CaptionDelivery({ doc, disabled }: Props) {
  const { client } = useEngine();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [info, setInfo] = useState<CaptionDeliveryInfo>();
  const [failed, setFailed] = useState(false);
  if (!client || doc.engine !== 'real' || !doc.output_id || !doc.captions.some(c => !c.removed)) return null;

  async function checkOrSave(sourceOnly?: boolean) {
    if (!client || busy) return;
    setBusy(true);
    setFailed(false);
    try {
      if (sourceOnly === undefined) {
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
    {open && createPortal(<Modal title={t('ci.exportSubs')} onClose={close}>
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
    </Modal>, document.body)}
  </>;
}
