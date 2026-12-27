import { useCallback, useEffect, useRef, useState } from 'react';
import { fmtClock, t } from '../i18n';
import { useEngine } from '../lib/engine';
import type { ReviewBatch, ReviewLine, ReviewVersion } from '../../../shared/sourceReview';

export function Evidence({ version, seek, act, locked, row, batch, request }: {
  row: string;
  batch: ReviewBatch;
  request?: {at:number; note:string};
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
  const [fixing, setFixing] = useState(-1);
  const [draft, write] = useState('');
  const [busy, checking] = useState(false);
  const [answer, setAnswer] = useState<{text:string; model:string}>();
  const [error, fail] = useState(false);
  const target = useRef<HTMLDetailsElement>(null);
  const [complete, setComplete] = useState(false);
  const [resolve, setResolve] = useState<string>();
  const handled = useRef<typeof request>(undefined);
  const corrected = (line: ReviewLine, i: number) => {
    const fix = version.corrections?.[i];
    return fix?.key === key && fix?.original === line.text ? fix.text : line.text;
  };
  const start = useCallback((line: ReviewLine, i: number) => {
    seek(line.start);
    setComplete(false);
    setFixing(i);
    setAnswer(undefined);
    fail(false);
    const fix = version.corrections?.[i];
    write(fix?.key === key && fix?.original === line.text ? fix.text : line.text);
  }, [seek, version.corrections, key]);
  useEffect(() => {
    if (!request || !target.current || request === handled.current || busy || fixing >= 0) return;
    target.current.open = true;
    if (!lines?.length) return;
    handled.current = request;
    const distance = (x: ReviewLine) => Math.max(0, x.start - request.at, request.at - x.end);
    const i = lines.reduce((best, x, j) => distance(x) < distance(lines[best]) ? j : best, 0);
    start(lines[i], i);
    setResolve(request.note);
    requestAnimationFrame(() => target.current?.querySelector('textarea')?.scrollIntoView({block:'nearest'}));
  }, [request, lines, busy, fixing, start]);
  const suggest = async (line: ReviewLine, i: number) => {
    if (!client || busy) return;
    checking(true);
    fail(false);
    try {
      setAnswer(await client.reviewProofread({ batch:batch.id, round:batch.round, row, stamp:version.stamp,
        key, index:i, original:line.text }));
    } catch { fail(true); }
    finally { checking(false); }
  };
  const save = async (line: ReviewLine, i: number, value: string) => {
    if (await act({action:'correctText', stamp:version.stamp, key, index:i, original:line.text,
      resolve: complete && i === fixing && value.trim() !== line.text ? resolve : undefined,
      text:value.trim() === line.text ? '' : value.trim()})) {
      setFixing(-1);
      setResolve(undefined);
    }
  };
  const [exportError, setExportError] = useState(false);
  async function exportSrt() {
    const clock = (s: number) => {
      const ms = Math.round(s*1000);
      return [Math.floor(ms/3600000), Math.floor(ms/60000)%60, Math.floor(ms/1000)%60]
        .map(n => String(n).padStart(2,'0')).join(':') + ',' + String(ms%1000).padStart(3,'0');
    };
    const srt = lines?.map((line,i) => [i+1, clock(line.start) + ' --> ' + clock(line.end),
      corrected(line,i).replace(/\s*\n\s*/g,' ')].join('\n')).join('\n\n');
    setExportError(false);
    try {
      if (srt) await window.desk.saveText('transcript.srt', srt + '\n');
    } catch { setExportError(true); }
  }
  if (!report) return null;
  return (
    <>
    {key && <details ref={target} className="sr-proof" data-testid="sr-proof"
      onToggle={e => setOpen(e.currentTarget.open)}>
      <summary>{t('sr.checkText')} · {report.lines}
        {report.lines != null && report.lines * 30 < report.audioSeconds && <small>{t('sr.fewLines')}</small>}
      </summary>
      {lines?.length === 0 && <small role="alert">{t('sr.text_failed')}</small>}
      {!!lines?.length && <button className="btn sm" disabled={fixing >= 0} onClick={exportSrt}>{t('sr.exportSrt')}</button>}
      {exportError && <small role="alert">{t('sr.srtError')}</small>}
      {lines?.map((line,i) => {
        const note = version.annotations?.[i];
        const shown = corrected(line, i);
        return <article key={i}>
          <button className="btn sm" onClick={() => seek(line.start)}>{fmtClock(line.start, true)}</button>
          {line.fact && <b> {t('sr.fact')}</b>}
          {line.repeat && <small> {t('sr.repeatText')}</small>}
          <p>{shown}</p>
          {shown !== line.text && <small><s>{line.text}</s></small>}
          {fixing === i ? <>
            <small>{t('sr.fixHelp')}</small>
            {resolve && <label><input type="checkbox" checked={complete} onChange={e => setComplete(e.target.checked)} />
              {t('sr.resolveText')}</label>}
            <textarea aria-label={t('sr.fixText')} maxLength={1500} value={draft} onChange={e => write(e.target.value)} />
            <button className="btn sm" disabled={busy || locked} onClick={() => void suggest(line,i)}>
              {t(busy ? 'sr.aiWorking' : 'sr.proofread')}
            </button>
            {error && <small role="alert">{t('sr.manualFix')}</small>}
            {answer && (answer.text === line.text ? <small>{t('sr.sameText')}</small> :
              <div className="sr-answer">
                <small>{t('sr.fixDraft')} · {answer.model}</small>
                <p>{answer.text}</p>
                <button className="btn sm" disabled={locked} onClick={() => write(answer.text)}>{t('sr.accept')}</button>
              </div>)}
            <div className="sr-line">
              <button className="btn sm" disabled={busy || locked} onClick={() => setFixing(-1)}>{t('sr.cancel')}</button>
              <button className="btn sm primary" disabled={busy || locked || !draft.trim()}
                onClick={() => void save(line,i,draft)}>{t('sr.saveFix')}</button>
            </div>
          </> : <div className="sr-line">
            <button className="btn sm" disabled={locked || fixing >= 0} onClick={() => { setResolve(undefined); start(line,i); }}>{t('sr.fixText')}</button>
            {shown !== line.text && <button className="btn sm ghost" disabled={locked || fixing >= 0}
              onClick={() => void save(line,i,'')}>{t('sr.undoFix')}</button>}
          </div>}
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
    </details>}
    <details className="sr-evidence" data-testid="sr-analysis">
      <summary>{t('sr.localFrames', { n: report.frames })} {report.audioSeconds > 0 && ' · ' + fmtClock(report.audioSeconds)}</summary>
      <>
        {!version.poster && <small>{t('sr.faceFrames', { n: report.faceChecks })}</small>}
        {report.db !== undefined && <p>{t('sr.levels', { db: report.db, low: report.rumble ?? 0, peaks: report.peaks ?? 0 })}</p>}
        {report.backgroundDb != null && <small>{t('sr.backgroundDb', { db: report.backgroundDb })}</small>}
        {report.pulses?.map((p) => (
          <button key={p.start} className="btn ghost sm" onClick={() => seek(p.start)}>
            {fmtClock(p.start)} – {fmtClock(p.end)} · {t(p.possibleMusic ? 'sr.musicHint' : 'sr.pulseHint')} {p.bpm} BPM
          </button>
        ))}
        {!version.poster && <p>{t(`sr.text_${report.asr}`)}</p>}
      </>
    </details>
    </>
  );
}
