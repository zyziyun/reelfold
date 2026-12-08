// Your numbers: what Reelfold saves her, from the local value ledger (shared/ledger.ts, <userData>/ledger.jsonl).
// Everything is read on this Mac: the ledger, the project list and the calendar. Nothing is sent anywhere.
// TODO: 7-day views per post need the YouTube Analytics scope (yt-analytics.readonly), which the app does not ask
// for today; post numbers stay the ones typed in Publish › Numbers until it does.
import { useEffect, useMemo, useState } from 'react';
import type { LedgerEvent } from '../../../shared/ledger';
import { summarize } from '../../../shared/ledger';
import { fmtMinutes, fmtNumber, t } from '../i18n';
import { useLoad } from '../lib/engine';
import { useHistory } from '../lib/history';
import './numbers.css';

function Tile({ label, value, hint, testId }: { label: string; value: string | null; hint: string; testId: string }) {
  return (
    <div className="num-tile" data-testid={testId}>
      <span className="muted">{label}</span>
      <b className={value == null ? 'none' : ''}>{value ?? t('num.none')}</b>
      <span className="muted">{hint}</span>
    </div>
  );
}

const pct = (a: number, b: number) => (b ? `${Math.round((a / b) * 100)}%` : null);

export function Numbers() {
  const [events, setEvents] = useState<LedgerEvent[] | null>(null);
  const { data: hist } = useHistory();
  const { data: cal } = useLoad((c) => c.calendar(undefined, { queue: false }).catch(() => c.calendar()), []);
  useEffect(() => {
    void window.desk.ledger
      .read()
      .then(setEvents)
      .catch(() => setEvents([]));
  }, []);
  const s = useMemo(() => {
    const projects = (hist?.items ?? []).map((i) => ({ id: i.id, created: i.created == null ? null : i.created < 1e12 ? i.created * 1000 : i.created }));
    return summarize(events ?? [], projects, cal?.posts ?? []);
  }, [events, hist, cal]);
  return (
    <div className="scroll" data-testid="numbers">
      <div className="pg num-pg">
        <h1>{t('num.title')}</h1>
        <p className="muted num-lead">{t('num.lead')}</p>
        {events && !events.length ? (
          <p className="muted" data-testid="numbers-empty">{t('num.empty')}</p>
        ) : (
          <div className="num-tiles">
            <Tile label={t('num.first')} value={s.firstMin == null ? null : fmtMinutes(s.firstMin)} hint={t('num.firstHint')} testId="num-first" />
            <Tile label={t('num.wait')} value={s.medianMin == null ? null : fmtMinutes(s.medianMin)} hint={t('num.waitHint')} testId="num-wait" />
            <Tile label={t('num.active')} value={s.activePerVideo == null ? null : fmtMinutes(s.activePerVideo)} hint={t('num.activeHint', { n: s.ready })} testId="num-active" />
            <Tile label={t('num.asIs')} value={pct(s.asIs, s.ready)} hint={s.editsPerVideo == null ? t('num.asIsHint0') : t('num.asIsHint', { n: fmtNumber(s.editsPerVideo) })} testId="num-asis" />
            <Tile label={t('num.posted')} value={pct(s.posted7, s.posted7Of)} hint={t('num.postedHint', { a: s.posted7, b: s.posted7Of })} testId="num-posted" />
            <Tile label={t('num.qc')} value={s.ready ? fmtNumber(s.qcOverrides) : null} hint={t('num.qcHint')} testId="num-qc" />
          </div>
        )}
        <p className="muted num-foot">{t('num.local', { n: s.made })}</p>
      </div>
    </div>
  );
}
