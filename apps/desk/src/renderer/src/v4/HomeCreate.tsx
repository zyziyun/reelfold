// Home's starts: a compact "Start from" row under the composer. Four kinds of video she makes from her own footage
// (talking head, long recording to clips, vlog, promo / product) each fill in the request; Record yourself is the
// composer's own button. With Settings › Advanced › Experimental on, the AI-generated series formats, the learning
// workspace and "Write a script" join the row (each opens Create's own screen). "Keep creating" lists her series in
// progress whenever she has any, so a series made before stays one click away.
import { useEffect, useRef } from 'react';
import { BookOpen, Film, Mic, Mountain, Package, PenLine } from 'lucide-react';
import type { Format, SeriesSummary } from '../../../shared/create';
import { t, type MessageKey } from '../i18n';
import { useCreate, useCreateLoad, msgText } from '../create/api';
import { FormatArt, l10n } from '../create/bits';
import { useCreateEnabled, useExperimental } from '../create/flag';
import { createHref } from '../create/routes';
import { media } from './kit';
import '../create/create.css';

const cache: { formats: Format[] | null; series: SeriesSummary[] | null } = { formats: null, series: null };

/** The four starts: the title on the chip, the tip, the request it fills in (sent as written). */
export const HOME_STARTS: { id: string; icon: typeof Film; title: MessageKey; tip: MessageKey; prompt: MessageKey }[] = [
  { id: 'talking', icon: Mic, title: 'home.start.talking', tip: 'home.start.talkingSub', prompt: 'home.idea2Prompt' },
  { id: 'long', icon: Film, title: 'home.start.clips', tip: 'home.start.clipsSub', prompt: 'prune.start.longPrompt' },
  { id: 'vlog', icon: Mountain, title: 'prune.start.vlog', tip: 'prune.start.vlogSub', prompt: 'prune.start.vlogPrompt' },
  { id: 'promo', icon: Package, title: 'prune.start.promo', tip: 'prune.start.promoSub', prompt: 'prune.start.promoPrompt' },
];

function statusClass(code?: string): string {
  if (!code) return '';
  if (code.endsWith('.pick') || code.endsWith('.you')) return 'you';
  if (code.endsWith('.making') || code.endsWith('.board')) return 'run';
  if (code.endsWith('.ready') || code.endsWith('.assemble')) return 'ok';
  return '';
}

/** The start row. ``onPick`` fills the composer with a start's request; ``scrollTo``: #/create landed here. */
export function HomeStartFrom({ scrollTo, onPick }: { scrollTo?: boolean; onPick: (prompt: string) => void }) {
  const createOn = useCreateEnabled();
  const box = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (scrollTo) box.current?.scrollIntoView({ block: 'center' });
  }, [scrollTo]);
  return (
    <section className="ux-startfrom" ref={box} data-testid="home-start-from">
      <span className="lbl">{t('create.start.title')}</span>
      {HOME_STARTS.map((x) => (
        <button key={x.id} type="button" className="ux-sf" onClick={() => onPick(t(x.prompt))} data-tip={t(x.tip)} data-testid="home-start" data-start={x.id}>
          <x.icon className="ico" />
          {t(x.title)}
        </button>
      ))}
      {createOn && <RecoverRecordings />}
      {createOn && <ExperimentalStarts />}
    </section>
  );
}

/** A recording that survived an app quit: handed to the engine once (it remuxes, the inbox says so). */
function RecoverRecordings() {
  const c = useCreate();
  useEffect(() => {
    if (!c) return;
    void window.desk.rec
      ?.recover()
      .then((rows) => (rows.length ? c.recover() : null))
      .catch(() => undefined);
  }, [c]);
  return null;
}

function ExperimentalStarts() {
  return useExperimental() ? <FormatStarts /> : null;
}

/** Settings › Advanced › Experimental: the learning workspace, the AI-generated series formats, Write a script. */
function FormatStarts() {
  const { data } = useCreateLoad((x) => x.formats(), []);
  if (data) cache.formats = data.formats;
  const fmts = (data?.formats ?? cache.formats ?? []).filter((f) => f.id !== 'record');
  return (
    <>
      <a className="ux-sf" href={createHref({ screen: 'learning' })} data-tip={t('learning.flow')} data-testid="home-create-learning">
        <BookOpen className="ico" />
        {t('learning.creation')}
      </a>
      {fmts.map((f) => (
        <a key={f.id} className="ux-sf" href={createHref({ screen: 'new', format: f.id })} data-tip={l10n(f.blurb)} data-testid={`create-fmt-${f.id}`}>
          <span className="art">
            <FormatArt id={f.id} badge={false} />
          </span>
          {l10n(f.labels)}
        </a>
      ))}
      <a className="ux-sf" href={createHref({ screen: 'new' })} data-tip={t('create.start.scriptTip')} data-testid="home-start-script">
        <PenLine className="ico" />
        {t('create.start.script')}
      </a>
    </>
  );
}

/** Her series in progress (scripts, episodes being made): a compact list, only when there are any. */
export function HomeKeepCreating() {
  const on = useCreateEnabled();
  return on ? <KeepCreating /> : null;
}

function KeepCreating() {
  const { data: s } = useCreateLoad((x) => x.listSeries(), []);
  const { data: f } = useCreateLoad((x) => x.formats(), []);
  if (s) cache.series = s.series;
  if (f) cache.formats = f.formats;
  const rows = s?.series ?? cache.series ?? [];
  const fmts = f?.formats ?? cache.formats ?? [];
  if (!rows.length) return null;
  return (
    <section className="ux-sec" data-testid="home-keep-creating">
      <div className="ux-sech">
        <h2>{t('create.continue.title')}</h2>
        <span className="muted">{rows.length}</span>
      </div>
      <div className="card ux-hlist">
        {rows.slice(0, 6).map((x) => {
          const fm = fmts.find((y) => y.id === x.format);
          const fname = fm ? l10n(fm.labels) : x.format;
          return (
            <div key={x.id} className="ux-hrow">
              <a className="ux-hrow-main" href={createHref({ screen: 'series', sid: x.id, tab: 'bible' })} data-testid="create-series-card">
                <span className="ux-sfcv">{x.cover ? <img src={media(x.cover)} alt="" /> : <FormatArt id={x.format} badge={false} />}</span>
                <span className="tx">
                  <b className="clamp1">{x.name}</b>
                  <span className="muted clamp1">
                    {x.last ? (x.planned ? t('create.series.epOf', { format: fname, n: x.last, total: x.planned }) : t('create.series.ep', { format: fname, n: x.last })) : t('create.series.noEp', { format: fname })}
                  </span>
                </span>
              </a>
              {x.status && <span className={`cr-pill ${statusClass(x.status.code)}`}>{msgText(x.status)}</span>}
            </div>
          );
        })}
      </div>
    </section>
  );
}
