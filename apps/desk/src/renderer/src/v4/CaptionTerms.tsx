import { useRef, useState } from 'react';
import { Replace, Square, Volume2, X } from 'lucide-react';
import type { CorrectionStep, EngineClient, TermHit } from '../../../shared/engineClient';
import { fmtClock, t } from '../i18n';
import { media } from './kit';
import { errText } from './msg';
import './CaptionTerms.css';

function pauseOnDetach(el: HTMLAudioElement | null) {
  if (el) return () => el.pause();
}

interface Props {
  item: string;
  client: EngineClient;
  from: string;
  to: string;
  disabled: boolean;
  pause(): void;
  reload(): void;
}

export function CaptionTerms({item, client, from, to, disabled, pause, reload}: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [partial, setPartial] = useState(false);
  const [listening, listen] = useState<number>();
  const [query, setQuery] = useState('');
  const [replacement, setReplacement] = useState('');
  const [matches, show] = useState<TermHit[]>();
  const [skipped, setSkipped] = useState(0);
  const [selected, select] = useState(new Set<number>());
  const [saved, receipt] = useState<CorrectionStep[]>([]);
  const [restored, setRestored] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, fail] = useState('');
  const term = query.trim();
  const next = replacement.trim();
  function reset() {
    listen(undefined);
    show(undefined);
    select(new Set());
    setSkipped(0);
    setRestored(false);
    fail('');
  }
  async function submit(action: 'find' | 'apply' | 'undo') {
    if (busy) return;
    listen(undefined);
    setBusy(true);
    fail('');
    try {
      if (action === 'find') {
        reset();
        const result = await client.captionTerms(item, {action, term, partial});
        show(result.matches);
        setSkipped(result.skipped);
      } else if (action === 'apply' && matches) {
        const rows = matches.flatMap(({clip, cue, position, revision}, i) =>
          selected.has(i) ? [{clip, cue, position, revision}] : []);
        const result = await client.captionTerms(item, {action, term, partial, replacement: next, rows});
        receipt(result.steps);
        reset();
        reload();
      } else if (action === 'undo') {
        await client.captionTerms(item, {action, rows: saved});
        receipt([]);
        setRestored(true);
        reload();
      }
    } catch (e) {
      fail(errText(e));
    } finally { setBusy(false); }
  }
  const done = saved.length > 0;
  return <>
    <button className="btn ghost sm term-open" disabled={disabled} data-testid="caption-terms"
      aria-label={t('terms.title')} data-tip={t('terms.title')} onClick={() => {
        pause();
        reset();
        receipt([]);
        setPartial(false);
        setQuery(from);
        setReplacement(to);
        dialog.current?.showModal();
      }}><Replace className="ico" /><span>{t('terms.short')}</span></button>
    <dialog className="caption-terms" aria-label={t('terms.title')} ref={dialog} onClose={() => listen(undefined)} onCancel={e => { if (busy) e.preventDefault(); }}>
      <header>
        <h2>{t('terms.title')}</h2>
        <button className="btn ghost icon" disabled={busy} aria-label={t('c.close')} onClick={() => dialog.current?.close()}><X className="ico" /></button>
      </header>
      {done ? <section role="status">
        <p>{saved.length} {t('terms.saved')}</p>
        <button className="btn" disabled={busy} onClick={() => void submit('undo')}>{t('terms.undo')}</button>
      </section> : <>
        <p className="muted">{t('terms.scope')}</p>
        <form onSubmit={e => {e.preventDefault(); if (term) void submit('find');}}>
          <input className="inp" autoFocus maxLength={200} disabled={busy} aria-label={t('terms.term')} placeholder={t('terms.term')}
            value={query} onChange={e => {reset(); setQuery(e.target.value);}} />
          <input className="inp" maxLength={200} disabled={busy} aria-label={t('terms.to')} placeholder={t('terms.to')}
            value={replacement} onChange={e => setReplacement(e.target.value)} />
          <button className="btn" disabled={busy || !term}>{busy ? t('c.loading') : t('terms.find')}</button>
        </form>
        <label className="term-mode"><input type="checkbox" checked={partial} disabled={busy}
          data-testid="term-partial" onChange={e => { reset(); setPartial(e.target.checked); }} />
          {t('terms.partial')}
        </label>
        {restored && <p role="status">{t('terms.restored')}</p>}
        {skipped > 0 && <p>{t('terms.skip')} · {skipped}</p>}
        {matches?.length === 0 && <p role="status">{t('terms.none')}</p>}
        {!!matches?.length && <>
          <div className="term-list">
            {matches.map((hit,i) => <div key={i} className="term-hit">
            <label>
              <input type="checkbox" checked={selected.has(i)} disabled={busy} onChange={() => {
                const copy = new Set(selected);
                if (copy.has(i)) copy.delete(i); else copy.add(i);
                select(copy);
              }} />
              <span><small>{hit.title} · {fmtClock(hit.at, true)}</small>
                {hit.left}<mark>{term}</mark>{next && next !== term && <> → <strong>{next}</strong></>}{hit.right}
              </span>
            </label>
            {hit.audio && <button className="btn ghost icon" disabled={busy} data-testid="term-listen"
              aria-pressed={i === listening} aria-label={t(i === listening ? 'terms.stop' : 'terms.listen') + ' · ' + hit.title + ' · ' + fmtClock(hit.at, true)}
              title={t(i === listening ? 'terms.stop' : 'terms.listen')}
              onClick={() => { fail(''); listen(i === listening ? undefined : i); }}>
              {i === listening ? <Square className="ico" /> : <Volume2 className="ico" />}
            </button>}
            {i === listening && hit.audio && <audio autoPlay src={media(hit.audio.file, hit.revision)}
              onLoadedMetadata={e => { e.currentTarget.currentTime = Math.max(0, hit.audio!.start - .6); }}
              onTimeUpdate={e => { if (e.currentTarget.currentTime >= hit.audio!.end + .6) listen(undefined); }}
              onEnded={() => listen(undefined)} onError={() => { listen(undefined); fail(t('terms.noAudio')); }}
              ref={pauseOnDetach} />}
            </div>)}
          </div>
          <button className="btn primary" disabled={!selected.size || !next || term === next || busy}
            data-testid="apply-terms" onClick={() => void submit('apply')}>{t('terms.apply')} · {selected.size}/{matches.length}</button>
        </>}
      </>}
      {error && <p className="err" role="alert">{error}</p>}
    </dialog>
  </>;
}
