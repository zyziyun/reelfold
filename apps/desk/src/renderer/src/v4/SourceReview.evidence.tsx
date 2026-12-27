import { useEffect, useState } from 'react';
import { fmtClock, t } from '../i18n';
import { useEngine } from '../lib/engine';
import type { ReviewLine, ReviewVersion } from '../../../shared/sourceReview';

export function Evidence({ version, seek, act, locked }: {
  version: ReviewVersion;
  seek: (s: number) => void;
  act: (change: Record<string, unknown>) => Promise<boolean>;
  locked: boolean;
}) {
  const { client } = useEngine();
  const report = version.scan?.analysis;
  const key = report?.transcript;
  const [open, setOpen] = useState(false);
  const [lines, setLines] = useState<ReviewLine[]>();
  const [index, edit] = useState(-1);
  const [text, setText] = useState('');
  useEffect(() => {
    let stale = false;
    if (client && key && open) {
      client.reviewTranscript(key).then((result) => {
        if (!stale) setLines(result);
      }).catch(() => { if (!stale) setLines([]); });
    }
    return () => { stale = true; };
  }, [client, key, open]);
  if (!report) return null;
  return (
    <details className="sr-evidence" onToggle={(e) => setOpen(e.currentTarget.open)} data-testid="sr-analysis">
      <summary>{t('sr.localFrames', { n: report.frames })} {report.audioSeconds > 0 && ' · ' + fmtClock(report.audioSeconds)}</summary>
      {open && <>
        {!version.poster && <small>{t('sr.faceFrames', { n: report.faceChecks })}</small>}
        {report.db !== undefined && <p>{t('sr.levels', { db: report.db, low: report.rumble ?? 0, peaks: report.peaks ?? 0 })}</p>}
        {report.backgroundDb != null && <small>{t('sr.backgroundDb', { db: report.backgroundDb })}</small>}
        {report.pulses?.map((p) => (
          <button key={p.start} className="btn ghost sm" onClick={() => seek(p.start)}>
            {fmtClock(p.start)} – {fmtClock(p.end)} · {t(p.possibleMusic ? 'sr.musicHint' : 'sr.pulseHint')} {p.bpm} BPM
          </button>
        ))}
        {!version.poster && <p>{t(`sr.text_${report.asr}`)}</p>}
        {key && lines?.length === 0 && <small role="alert">{t('sr.text_failed')}</small>}
        {lines?.map((line, i) => {
          const note = version.annotations?.[i];
          return <article key={i}>
            <button className="btn sm" onClick={() => seek(line.start)}>{fmtClock(line.start, true)}</button>
            {line.fact && <b> {t('sr.fact')}</b>}
            {line.repeat && <small> {t('sr.repeatText')}</small>}
            <p>{line.text}</p>
            {note?.original === line.text && <p className="sr-annotation">{note.text}</p>}
            {index === i ? <>
              <textarea aria-label={t('sr.annotate')} maxLength={1500} value={text} onChange={(e) => setText(e.target.value)} />
              <div className="sr-line">
                <button className="btn sm" onClick={() => edit(-1)}>{t('sr.closeNote')}</button>
                <button className="btn sm primary" disabled={locked} onClick={async () => {
                  if (await act({ action: 'annotate', key, original: line.text, index, text })) edit(-1);
                }}>{t('sr.saveNote')}</button>
              </div>
            </> : <button disabled={locked} className="btn sm ghost" onClick={() => {
              edit(i);
              setText(note?.original === line.text ? note.text : '');
            }}>{t('sr.annotate')}</button>}
          </article>;
        })}
      </>}
    </details>
  );
}
