import { useState } from 'react';
import { fmtClock, getLang, t } from '../i18n';
import { useEngine } from '../lib/engine';
import type { ReviewBatch, ReviewHint, ReviewVersion, StoryDraft } from '../../../shared/sourceReview';

export function Story({ batch, row, version, position, seek, act, adopt, locked, editable }: {
  batch: ReviewBatch;
  row: string;
  version: ReviewVersion;
  position: () => number;
  seek: (at: number) => void;
  act: (change: Record<string, unknown>) => Promise<boolean>;
  adopt: (hint: ReviewHint) => void;
  editable: boolean;
  locked: boolean;
}) {
  const { client } = useEngine();
  const [open, show] = useState(false);
  const [brief, setBrief] = useState(batch.brief ?? {topic: '', context: '', references: ''});
  const [draft, setDraft] = useState<StoryDraft>();
  const [at, pin] = useState<number>();
  const [text, write] = useState('');
  const [active, run] = useState(false);
  const [error, fail] = useState(false);
  const [saved, mark] = useState(false);
  const hint = version.scan?.hints.find(h => h.id === draft?.choice);
  const disabled = active || locked;
  const stamp = version.stamp;
  const cues = version.story ?? [];
  const save = async (remove = false) => {
    const time = at ?? position();
    if (await act({ action: 'story', stamp, brief, at: time, text: remove ? '' : text, remove })) {
      mark(true);
      pin(undefined);
      write('');
      setDraft(undefined);
    }
  };
  const generate = async () => {
    if (!client) return;
    const time = at ?? position();
    if (at == null) write(cues.find(c => Math.abs(c.at - time) < 0.0005)?.text ?? '');
    pin(time);
    mark(false);
    run(true);
    fail(false);
    setDraft(undefined);
    try {
      const result = await client.reviewStory({batch: batch.id, round: batch.round, row, stamp,
        at: time, language: getLang(), brief});
      setDraft(result);
    } catch { fail(true); }
    finally { run(false); }
  };
  return <details className="sr-evidence sr-story" data-testid="sr-story" onToggle={e => show(e.currentTarget.open)}>
    <summary>{t('sr.story')}{cues.length > 0 && ' · ' + cues.length}</summary>
    {open && <div className="sr-story-fields">
      <small>{t('sr.storyHelp')}</small>
      {(['topic','context','references'] as const).map(key =>
        <label key={key}>{t(`sr.${key}`)}
          <textarea data-testid={'sr-' + key} rows={key === 'topic' ? 1 : 2}
            disabled={disabled} maxLength={{topic:180, context:1200, references:1800}[key]}
            value={brief[key]} onChange={e => {
              mark(false); setDraft(undefined); setBrief({...brief, [key]:e.target.value});
            }} />
        </label>)}
      <div className="sr-line">
        <button className="btn sm" data-testid="sr-expand-story" disabled={disabled || !client} onClick={() => void generate()}>
          {t(active ? 'sr.writing' : 'sr.expandStory')}</button>
        {at != null && <button className="btn sm ghost" onClick={() => seek(at)}>{fmtClock(at, true)}</button>}
      </div>
      {error && <small role="alert">{t('sr.storyError')}</small>}
      {draft && <>
        <small>{draft.model} · {t(draft.vision ? 'sr.withFrame' : 'sr.signalsOnly')}</small>
        <p>{draft.narration}</p>
        <small>{t('sr.fact')} · {draft.check || t('sr.verifyDraft')}</small>
        <button className="btn sm" disabled={disabled || text.length + draft.narration.length + (text ? 1 : 0) > 1500}
          onClick={() => write([text, draft.narration].filter(Boolean).join('\n'))}>{t('sr.useDraft')}</button>
        <p className="sr-annotation">{draft.reason}</p>
        {hint && editable && <button className="btn sm" disabled={disabled} onClick={() => adopt(hint)}>
          {t('sr.adopt')} · {fmtClock(hint.at, true)} · {t(`sr.why_${hint.reason}`)}
        </button>}
      </>}
      <label>{t('sr.narration')}
        <textarea data-testid="sr-narration" disabled={disabled} value={text} maxLength={1500}
          onFocus={() => {
            if (at == null) {
              const time = position();
              pin(time);
              write(cues.find(c => Math.abs(c.at - time) < 0.0005)?.text ?? '');
            }
          }} onChange={e => { write(e.target.value); mark(false); }} />
      </label>
      <div className="sr-line">
        <button className="btn sm primary" data-testid="sr-save-story" disabled={disabled}
          onClick={() => void save()}>{t('sr.saveStory')}</button>
        {at != null && <button className="btn sm ghost" disabled={disabled} onClick={() => {
          pin(undefined); write(''); setDraft(undefined); fail(false);
        }}>{t('sr.closeNote')}</button>}
        {at != null && !text.trim() && cues.some(c => c.at === at) && <button className="btn sm ghost"
          disabled={disabled} onClick={() => void save(true)}>{t('sr.remove')}</button>}
        {saved && <small role="status">{t('sr.storySaved')}</small>}
      </div>
      {cues.map(c => <div key={c.at} className="sr-annotation">
        <button className="btn sm" disabled={disabled || at != null} data-testid="sr-story-cue" onClick={() => {
          pin(c.at); seek(c.at); write(c.text); setDraft(undefined); mark(false);
        }}>{fmtClock(c.at, true)} · {t('sr.edit')}</button>
        <p>{c.text}</p>
      </div>)}
    </div>}
  </details>;
}
