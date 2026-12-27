import { useState } from 'react';
import { fmtClock, getLang, t } from '../i18n';
import { useEngine } from '../lib/engine';
import type { ReviewBatch, ReviewVersion } from '../../../shared/sourceReview';

type Advice = { at: number; action: string; reason: string; model: string; vision: boolean };
const frame = ['brighter', 'darker', 'smooth', 'left', 'right', 'bottom'] as const;
const span = ['cut', 'fasterHere', 'slowerHere', 'crop', 'denoise', 'triptych', 'photoIdea'] as const;
const labels: Record<string, (typeof frame)[number] | (typeof span)[number]> = {
  photo: 'photoIdea', speed: 'fasterHere', slow: 'slowerHere',
};

export function Advice({ batch, row, version, position, seek, prepare, locked, photos, vision }: {
  batch: ReviewBatch;
  row: string;
  version: ReviewVersion;
  position: () => number;
  seek: (s: number) => void;
  prepare: (action: string, at: number) => void;
  locked: boolean;
  photos: boolean;
  vision: boolean;
}) {
  const { client } = useEngine();
  const [active, run] = useState(false);
  const [failed, fail] = useState(false);
  const [result, set] = useState<Advice>();
  const ask = async () => {
    if (!client || active) return;
    const at = position();
    run(true);
    fail(false);
    set(undefined);
    try {
      const reply = await client.reviewRecommend({ batch: batch.id, round: batch.round, row,
        stamp: version.stamp, language: getLang(), at, photos });
      set({ ...reply, at });
    } catch { fail(true); }
    finally { run(false); }
  };
  return <section className="sr-advice" data-testid="sr-advice">
    <div className="sr-line">
      <button className="btn sm" disabled={locked || active || !client} onClick={() => void ask()} data-testid="sr-ask-here">
        ✦ {t(active ? 'sr.aiWorking' : 'sr.askHere')}
      </button>
    </div>
    {!vision && !result && <small>{t('sr.visionOff')}</small>}
    {failed && <small role="alert">{t('sr.askFailed')}</small>}
    {result && <div className="sr-answer" data-testid="sr-answer">
      <button className="btn sm ghost" onClick={() => seek(result.at)}>{fmtClock(result.at, true)} · {t('sr.fromAI')}</button>
      {result.vision && <p>{result.reason}</p>}
      <small>{result.model} · {t(result.vision ? 'sr.withFrame' : 'sr.signalsOnly')}</small>
      {result.action === 'keep' ? <b>{t('sr.keepHere')}</b> :
        <button className="btn sm" disabled={locked} onClick={() => prepare(labels[result.action] ?? result.action, result.at)}>
          {t('sr.tryPreview')} · {t(`sr.${labels[result.action] ?? [...frame, ...span].find(k => k === result.action) ?? 'tryHere'}`)}
        </button>}
    </div>}
    <details open={failed || undefined}>
      <summary>{t('sr.tryHere')}</summary>
      <small>{t('sr.atFrame')}</small>
      <div className="sr-line">
        {frame.map(k => <button key={k} className="btn sm" disabled={locked}
          data-testid={'sr-quick-' + k} onClick={() => prepare(k, position())}>
          {['left','right','bottom'].includes(k) && t('sr.crop') + ' '}{t(`sr.${k}`)}
        </button>)}
      </div>
      <small>{t('sr.nearHere')}</small>
      <div className="sr-line">
        {span.filter(k => k !== 'denoise' || version.hasAudio !== false).map(k =>
          <button key={k} className="btn sm" disabled={locked} data-testid={'sr-quick-' + k}
            onClick={() => prepare(k, position())}>{t(`sr.${k}`)}</button>)}
      </div>
    </details>
  </section>;
}
