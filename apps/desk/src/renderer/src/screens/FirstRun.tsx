// First open: show the app by showing the app. One setup card over the real (dimmed) Home with three choices
// (look, language, where you post), then spotlights over the real controls. Replays start at the first
// spotlight and leave setup alone. Skippable at every step (Esc), keys move it (arrows, Return).
// Help › Show the Tour and Settings › General (#/welcome). AI is not a step: it is optional and lives in Settings › AI.
// The one-time downloads start the moment it opens and run in the background (the Home banner shows them).
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ArrowLeft, ArrowRight, X } from 'lucide-react';
import type { SettingsMsg } from '../../../shared/deskApi';
import { DownloadStrip, useAssets, useAutoDownload } from '../components/assets';
import { BrandSymbol, BrandWordmark } from '../components/Brand';
import { ErrorBox } from '../components/ui';
import { LiteCard } from '../components/Lite';
import { UsageFirstRunCard } from '../components/UsageConsent';
import { LANGS, LOCALES, getLang, setLang, t, type MessageKey } from '../i18n';
import { defaultPlatformsFor } from '../lib/firstRun';
import { PlatformToggles } from '../settings/platformChoices';
import { IS_LITE } from '../../../shared/edition';
import { applyTheme, type AccentName, type ThemePref } from '../theme/tokens';
import { useAi } from '../lib/ai';
import { providerName } from '../../../shared/aiRoutes';
import { useArt } from '../lib/art';
import './tour/tour.css';

interface Mark {
  id: 'review' | 'record' | 'edit' | 'composer' | 'projects' | 'publish';
  /** the first selector that is on screen gets the spotlight; none: the card sits in the middle */
  targets: string[];
  title: MessageKey;
  body: MessageKey;
}

const MARKS: Mark[] = [
  { id: 'review', targets: ['[data-testid="source-review"]'], title: 'tour.review.title', body: 'tour.review.body' },
  { id: 'record', targets: ['[data-testid="composer-record"]'], title: 'tour.record.title', body: 'tour.record.body' },
  { id: 'edit', targets: ['[data-testid="home-import"]'], title: 'tour.edit.title', body: 'tour.edit.body' },
  { id: 'composer', targets: ['[data-testid="composer-input"]'], title: 'tour.composer.title', body: 'tour.composer.body' },
  { id: 'projects', targets: ['[data-testid="nav-projects"]'], title: 'tour.projects.title', body: 'tour.projects.body' },
  { id: 'publish', targets: ['[data-testid="nav-publish"]'], title: 'tour.publish.title', body: 'tour.publish.body' },
];

const STEP_KEY = 'firstRunStep';
const PAD = 8;

export function FirstRun({ settings, onDone, replay = false }: { settings: SettingsMsg; onDone: (s: SettingsMsg) => void; replay?: boolean }) {
  const assets = useAssets();
  useAutoDownload(replay ? null : assets);
  const marks = settings.createPage ? MARKS : MARKS.filter((mark) => mark.id !== 'record');
  const start = replay ? 1 : 0;
  // the step survives a page reload (an engine restart that had to change port): downloads never move the user
  const [step, setStepState] = useState<number>(() => {
    const n = Number(sessionStorage.getItem(STEP_KEY));
    return Number.isInteger(n) && n >= start && n <= marks.length ? n : start;
  });
  const setStep = (n: number) => {
    sessionStorage.setItem(STEP_KEY, String(n));
    setStepState(n);
  };
  const [lang, setL] = useState(settings.lang);
  const [theme, setTheme] = useState<ThemePref>(settings.theme ?? 'notebook-light');
  const [platforms, setPlatforms] = useState<string[]>(() => defaultPlatformsFor(getLang(), settings.defaultPlatforms));
  const [touched, setTouched] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const total = marks.length;
  const art = useArt();
  const { routes } = useAi();
  const primary = routes?.routes.default;

  // the tour points at Home and its sidebar
  useEffect(() => {
    if (location.hash !== '#/' && location.hash !== '') location.hash = '#/';
  }, []);

  const finish = useCallback(
    async (skipped: boolean, then = '#/') => {
      setErr(null);
      try {
        const pf = platforms.length ? platforms : defaultPlatformsFor(getLang());
        // the ONLY place first run is marked done: the explicit finish / skip (never a finished download)
        const s = replay ? settings : await window.desk.firstRun.complete(pf, skipped);
        sessionStorage.removeItem(STEP_KEY);
        location.hash = then;
        onDone(s);
      } catch (e) {
        setErr((e as Error).message.replace(/^Error invoking remote method '[^']+': (Error: )?/, ''));
      }
    },
    [platforms, replay, settings, onDone],
  );
  const next = useCallback(() => (step < total ? setStep(step + 1) : void finish(false)), [step, total, finish]);
  const back = useCallback(() => step > start && setStep(step - 1), [step, start]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (e.key === 'Escape') {
        e.preventDefault();
        void finish(true);
      } else if (e.key === 'ArrowRight' && tag !== 'INPUT' && tag !== 'TEXTAREA') {
        e.preventDefault();
        if (step === 0 && !platforms.length) return;
        next();
      } else if (e.key === 'ArrowLeft' && tag !== 'INPUT' && tag !== 'TEXTAREA') {
        e.preventDefault();
        back();
      } else if (e.key === 'Enter' && tag !== 'BUTTON' && tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'A') {
        e.preventDefault();
        if (step === 0 && !platforms.length) return;
        next();
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [step, next, back, finish, platforms.length]);

  const pickTheme = (th: ThemePref) => {
    setTheme(th);
    applyTheme(th, document.documentElement, (settings.accent ?? 'teal') as AccentName);
    void window.desk.setSettings({ theme: th }).then(onDoneQuiet);
  };
  // a setting changed while the tour stays open: the app follows (theme, language), first run is not done yet
  const onDoneQuiet = (s: SettingsMsg) => onDone({ ...s, firstRunDone: replay ? s.firstRunDone : false });

  const mark = step > 0 ? marks[step - 1] : null;
  return (
    <div className="tour" data-testid="first-run" data-step={mark ? mark.id : 'setup'} role="dialog" aria-modal="true" aria-label={t('tour.welcome.title')}>
      {mark ? (
        <Spotlight key={mark.id} mark={mark} n={step} total={total} onNext={next} onBack={step > start ? back : undefined} onSkip={() => void finish(true)} last={step === total} err={err} extra={replay ? null : <DownloadStrip status={assets} />} />
      ) : (
        <>
          <div className="tour-scrim" />
          <div className="tour-setup" data-testid="fr-setup">
            {art && (
              <div className="tour-art" aria-hidden="true" data-testid="tour-art" data-art={art.id}>
                <img src={art.url} alt="" decoding="async" style={{ objectPosition: art.pos }} />
              </div>
            )}
            <div className="tour-in">
              <div className="row">
                <span className="fr-brand" data-testid="fr-brand">
                  <BrandSymbol size={28} />
                  <BrandWordmark height={16} />
                  {lang === 'zh-CN' ? <span className="zh">千剪</span> : null}
                </span>
                <span className="sp" />
                <button className="btn ghost sm" onClick={() => void finish(true)} data-testid="fr-skip">
                  {t('tour.skip')}
                </button>
              </div>
              <h1 className="tour-h">{t('tour.welcome.title')}</h1>
              <p className="tour-lead">{t('tour.welcome.lead')}</p>
              <div className="tour-rows">
                <div className="tour-row">
                  <span className="tour-lbl">{t('tour.setup.theme')}</span>
                  <div className="seg" role="radiogroup" aria-label={t('tour.setup.theme')} data-testid="fr-theme">
                    {(
                      [
                        ['notebook-light', 's2.theme.light'],
                        ['studio-dark', 's2.theme.dark'],
                        ['system', 's2.theme.system'],
                      ] as [ThemePref, MessageKey][]
                    ).map(([v, k]) => (
                      <button key={v} role="radio" aria-checked={theme === v} className={theme === v ? 'on' : ''} onClick={() => pickTheme(v)} data-testid={`fr-theme-${v === 'notebook-light' ? 'light' : v === 'studio-dark' ? 'dark' : 'system'}`}>
                        {t(k)}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="tour-row">
                  <span className="tour-lbl">{t('tour.setup.lang')}</span>
                  <div className="seg" role="radiogroup" aria-label={t('tour.setup.lang')}>
                    {LANGS.map((l) => (
                      <button
                        key={l}
                        role="radio"
                        aria-checked={lang === l}
                        aria-pressed={lang === l}
                        className={lang === l ? 'on' : ''}
                        lang={LOCALES[l].intl}
                        data-testid={`fr-lang-${l}`}
                        onClick={() => {
                          setL(l);
                          setLang(l);
                          if (!touched) setPlatforms(defaultPlatformsFor(l, settings.defaultPlatforms));
                          void window.desk.setSettings({ lang: l }).then(onDoneQuiet);
                        }}
                      >
                        {LOCALES[l].label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="tour-row top" data-testid="fr-platforms">
                  <span className="tour-lbl">{t('tour.setup.platforms')}</span>
                  <div className="col" style={{ gap: 8, minWidth: 0 }}>
                    <PlatformToggles
                      value={platforms}
                      onChange={(v) => {
                        setTouched(true);
                        setPlatforms(v);
                      }}
                    />
                    <span className="muted small">{t('tour.setup.platformsHint')}</span>
                  </div>
                </div>
              </div>
              <p className="muted small tour-ai" data-testid="fr-ai-later">
                {t('tour.setup.ai')}{' '}
                {primary && <strong data-testid="fr-ai-default">{t('aiacc.default')} · {primary.provider === 'none' ? t('aiacc.none') : [primary.provider, ...primary.fallback].map(providerName).join(' → ')} </strong>}
                <button className="link" onClick={() => void finish(false, '#/settings/ai')} data-testid="fr-ai-link">
                  {t('tour.setup.aiLink')}
                </button>
              </p>
              {!replay && <DownloadStrip status={assets} />}
              <LiteCard />
              {!replay && <UsageFirstRunCard settings={settings} />}
              <p className="muted small" data-testid="fr-privacy">
                {t('s2.privacyLine')}
                {IS_LITE ? ` ${t('settings.privacyLite')}` : ''}
              </p>
              <ErrorBox error={err} />
              <div className="row tour-foot">
                <span className="muted small">{t('tour.keys')}</span>
                <span className="sp" />
                <button className="btn lg primary" disabled={!platforms.length} onClick={next} data-testid="fr-next">
                  {t('tour.start')}
                  <ArrowRight className="ico" />
                </button>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** The element the step points at, followed while the layout settles (the page loads under the tour). */
function useTarget(targets: string[]): Box | null {
  const [box, setBox] = useState<Box | null>(null);
  useLayoutEffect(() => {
    let raf = 0;
    let last = '';
    const find = () => {
      let el: Element | null = null;
      for (const s of targets) {
        const e = document.querySelector(s);
        if (e && (e as HTMLElement).offsetParent !== null) {
          el = e;
          break;
        }
      }
      if (el) {
        (el as HTMLElement).scrollIntoView?.({ block: 'nearest' });
        const r = el.getBoundingClientRect();
        const b = { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(Math.min(r.height, window.innerHeight - r.top - 16)) };
        const k = JSON.stringify(b);
        if (k !== last) {
          last = k;
          setBox(b);
        }
      } else if (last) {
        last = '';
        setBox(null);
      }
    };
    find();
    const tick = () => {
      find();
      raf = window.setTimeout(tick, 250);
    };
    raf = window.setTimeout(tick, 250);
    window.addEventListener('resize', find);
    return () => {
      window.clearTimeout(raf);
      window.removeEventListener('resize', find);
    };
  }, [targets]);
  return box;
}

function Spotlight({ mark, n, total, onNext, onBack, onSkip, last, err, extra }: { mark: Mark; n: number; total: number; onNext: () => void; onBack?: () => void; onSkip: () => void; last: boolean; err: string | null; extra?: ReactNode }) {
  const box = useTarget(mark.targets);
  const card = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  useLayoutEffect(() => {
    const c = card.current;
    if (!c) return;
    const cw = c.offsetWidth;
    const ch = c.offsetHeight;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    if (!box) {
      setPos({ left: (vw - cw) / 2, top: (vh - ch) / 2 });
      return;
    }
    const gap = 16;
    const clampY = (y: number) => Math.max(16, Math.min(vh - ch - 16, y));
    const clampX = (x: number) => Math.max(16, Math.min(vw - cw - 16, x));
    // right of a narrow target (the sidebar), else below, else above
    if (box.x + box.w + gap + cw < vw - 16 && box.w < vw / 2) setPos({ left: box.x + box.w + gap, top: clampY(box.y - 8) });
    else if (box.y + box.h + gap + ch < vh - 16) setPos({ left: clampX(box.x), top: box.y + box.h + gap });
    else setPos({ left: clampX(box.x), top: clampY(box.y - gap - ch) });
  }, [box]);
  useEffect(() => {
    card.current?.querySelector<HTMLButtonElement>('[data-testid="fr-next"]')?.focus();
  }, []);
  return (
    <>
      {box ? (
        <div className="tour-hole" style={{ left: box.x - PAD, top: box.y - PAD, width: box.w + PAD * 2, height: box.h + PAD * 2 }} data-testid="tour-hole" />
      ) : (
        <div className="tour-scrim" />
      )}
      <div ref={card} className="tour-coach" style={pos ? { left: pos.left, top: pos.top } : { visibility: 'hidden' }} data-testid="tour-coach" data-mark={mark.id}>
        <div className="row">
          <span className="muted small">{t('tour.stepOf', { n, total })}</span>
          <span className="sp" />
          <button className="btn ghost sm icon" onClick={onSkip} aria-label={t('tour.skip')} title={t('tour.skip')} data-testid="fr-skip">
            <X className="ico" />
          </button>
        </div>
        <h2 className="tour-h2">{t(mark.title)}</h2>
        <p className="tour-body">{t(mark.body)}</p>
        {extra}
        <ErrorBox error={err} />
        <div className="row tour-foot">
          <span className="tour-dots" aria-hidden="true">
            {Array.from({ length: total }, (_, i) => (
              <i key={i} className={i + 1 === n ? 'on' : ''} />
            ))}
          </span>
          <span className="sp" />
          {onBack && (
            <button className="btn ghost" onClick={onBack} data-testid="fr-back">
              <ArrowLeft className="ico" />
              {t('tour.back')}
            </button>
          )}
          <button className="btn lg primary" onClick={onNext} data-testid="fr-next">
            {last ? t('tour.done') : t('tour.next')}
            {!last && <ArrowRight className="ico" />}
          </button>
        </div>
      </div>
    </>
  );
}
