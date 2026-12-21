import { useRef, useState } from 'react';
import { t } from '../i18n';
import './workshop.css';

// These anchors belong only to packaging/sample/script.json, lines 2 and 3.
export function FirstCut({
  source,
  onOwn,
  onError,
  onSample,
}: {
  source: string;
  onSample: () => void;
  onOwn: () => void;
  onError: () => void;
}) {
  const player = useRef<HTMLVideoElement>(null);
  const [step, setStep] = useState(0);
  const [original, setOriginal] = useState(false);
  const [time, setTime] = useState(0);
  function replay(next: number, before = false) {
    setOriginal(before);
    setStep(next);
    const v = player.current;
    if (!v) return;
    v.currentTime = next === 2 && !before ? 12.72 : 9.07;
    void v.play().catch(() => {});
  }
  return (
    <div className="workshop" data-testid="practice">
      <b>{t('lab.lesson')}</b>
      <div style={{ position: 'relative', textAlign: 'center' }}>
        <video
          ref={player}
          controls
          playsInline
          src={source}
          style={{ maxWidth: '100%', maxHeight: 260 }}
          onError={onError}
          onLoadedMetadata={(e) => {
            e.currentTarget.currentTime = 9.07;
          }}
          onTimeUpdate={(e) => {
            const v = e.currentTarget;
            if (!original && step && v.currentTime >= 11.32 && v.currentTime < 12.72) v.currentTime = 12.72;
            setTime(v.currentTime);
          }}
        />
        {!original && step === 2 && time >= 12.72 && time < 14.5 && <strong className="practice-word">{t('lab.phrase')}</strong>}
      </div>
      <span role="status">{original ? t('ce.before') : [t('lab.gap'), t('lab.focus'), t('lab.done')][step]}</span>
      <div className="lab-actions">
        {step === 2 && (
          <button
            className="btn"
            onClick={() => {
              player.current?.pause();
              onSample();
            }}
          >
            {t('sample.tryTitle')}
          </button>
        )}
        {step < 2 && (
          <button className="btn primary" data-testid="practice-next" onClick={() => replay(step + 1)}>
            {step ? t('lab.emphasize') : t('lab.remove')}
          </button>
        )}
        <button className="btn" onClick={() => replay(step, !!step && !original)}>
          {!step ? t('lab.listen') : original ? t('ce.after') : t('ce.before')}
        </button>
        {step > 0 && (
          <button className="btn" data-testid="practice-undo" onClick={() => replay(step - 1)}>
            {t('lab.undo')}
          </button>
        )}
        <button
          className={step === 2 ? 'btn primary' : 'btn ghost'}
          onClick={() => {
            player.current?.pause();
            onOwn();
          }}
        >
          {t('lab.own')}
        </button>
      </div>
    </div>
  );
}
