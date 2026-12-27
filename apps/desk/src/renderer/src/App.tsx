import { useCallback, useEffect, useRef, useState } from 'react';
import { BarChart3, Calendar, Home as HomeIcon, LayoutGrid, PanelLeftClose, PanelLeftOpen, Scissors, Settings as SettingsIcon } from 'lucide-react';
import type { SettingsMsg } from '../../shared/deskApi';
import { AssetsBanner } from './components/assets';
import { UpdatePill, UpdateProvider } from './components/update';
import { BrandSymbol, BrandWordmark } from './components/Brand';
import { getLang, normalizeLang, setLang, t, type MessageKey } from './i18n';
import { EngineProvider, useEngine } from './lib/engine';
import { HistoryProvider, useHistory } from './lib/history';
import { InboxProvider, useInbox } from './lib/inbox';
import { setPrefs } from './lib/prefs';
import { setArtPref } from './lib/art';
import { trackUsage } from './lib/usage';
import { href, useRoute, type Route } from './lib/router';
import { PostNow } from './publish/PostNow';
import { FirstRun } from './screens/FirstRun';
import { UsageAsk } from './components/UsageConsent';
import { Publish } from './screens/Publish';
import { rememberNonSettings, SettingsShell } from './settings/SettingsShell';
import { applyTheme, type AccentName, type ThemePref } from './theme/tokens';
import { CalendarScreen } from './v4/Calendar';
import { Channels } from './v4/Channels';
import { Focus } from './v4/Focus';
import { SourceReview } from './v4/SourceReview';
import { Home } from './v4/Home';
import { InboxScreen } from './v4/Inbox';
import { OutputEditor } from './v4/OutputEditor';
import { Project } from './v4/Project';
import { Projects } from './v4/Projects';
import { Numbers } from './v4/Numbers';
import { UiProvider } from './v4/ui';
import { SupportLayer } from './support/Support';
import { ImportHost } from './v4/imports/Import';
import { CreateScreen, isCreateLanding, setCreatePrefs } from './create';
import { setStudioPrefs, useStudioEnabled } from './lib/studioFlag';
import { StudioProvider } from './lib/studioData';
import { useStudioAttention } from './lib/attention';
import { Studio } from './v4/Studio';

function NavLink({ to, on, icon, label, count, testId }: { to: Route; on: boolean; icon: React.ReactNode; label: string; count?: React.ReactNode; testId: string }) {
  return (
    <a href={href(to)} className={`nav ${on ? 'on' : ''}`} data-testid={testId} aria-current={on ? 'page' : undefined} title={label}
      aria-labelledby={count ? `${testId}-label ${testId}-count` : `${testId}-label`}>
      {icon}
      <span id={`${testId}-label`} className="label">{label}</span>
      {count}
    </a>
  );
}

/** System notifications when a run finishes or starts waiting for the creator (window in the background only). */
function useRunNotifications() {
  const { data } = useHistory();
  const studioOn = useStudioEnabled(); // the Studio tells her per video (useStudioAttention)
  const prev = useRef<Map<string, string>>(new Map());
  useEffect(() => {
    if (!data) return;
    const next = new Map<string, string>();
    for (const i of data.items) {
      const s = i.live?.state ?? '';
      next.set(i.id, s);
      const was = prev.current.get(i.id);
      // opt-in usage counts: a run finished (numbers only; a no-op unless she turned sharing on)
      if (prev.current.size && was === 'running' && s === 'done') trackUsage('batch_done', i.counts?.done || i.counts?.total ? { clips: i.counts.done || i.counts.total } : undefined);
      if (prev.current.size && was === 'running' && (s === 'done' || s === 'waiting') && !studioOn) {
        const you = s === 'waiting';
        void window.desk
          .notify?.(t(you ? 'notify.you' : 'notify.done', { name: i.name }), t(you ? 'notify.youBody' : 'notify.doneBody'), href({ name: 'project', id: i.id }))
          ?.catch(() => undefined);
      }
    }
    prev.current = next;
  }, [data, studioOn]);
  useEffect(() => {
    try {
      return window.desk.on('notify:open', (d) => {
        const r = (d as { route?: string }).route;
        if (r && r.startsWith('#/')) location.hash = r;
      });
    } catch {
      return undefined;
    }
  }, []);
}

function Shell({ onSettings, tour }: { tour: boolean; onSettings: (s: SettingsMsg) => void }) {
  const r = useRoute();
  const [folded, setCollapsed] = useState(() => localStorage.getItem('sidebar') === 'hidden');
  const [compact, setCompact] = useState(() => window.matchMedia('(max-width: 1120px)').matches);
  useEffect(() => {
    const query = window.matchMedia('(max-width: 1120px)');
    const sync = () => setCompact(query.matches);
    query.addEventListener('change', sync);
    return () => query.removeEventListener('change', sync);
  }, []);
  const collapsed = folded && !tour;
  const toggleButton = useRef<HTMLButtonElement>(null);
  const restoreFocus = useRef(false);
  useEffect(() => {
    if (restoreFocus.current) toggleButton.current?.focus();
    restoreFocus.current = false;
  }, [collapsed]);
  const menuLabel = t(collapsed ? 'sr.expand' : 'sr.collapse');
  const toggle = (
    <button ref={toggleButton} className="sidebar-toggle" data-testid="sr-menu" title={menuLabel} aria-label={menuLabel}
      aria-expanded={!collapsed} aria-controls="app-navigation" onClick={() => {
        restoreFocus.current = true;
        localStorage.setItem('sidebar', collapsed ? 'visible' : 'hidden');
        setCollapsed(!collapsed);
      }}>
      {collapsed ? <PanelLeftOpen className="ico" /> : <PanelLeftClose className="ico" />}
    </button>
  );
  const { info, error } = useEngine();
  const { live } = useHistory();
  const inbox = useInbox();
  const studioOn = useStudioEnabled();
  useRunNotifications();
  useStudioAttention();
  const running = live.filter((i) => i.live?.state === 'running').length;
  const nIn = inbox.items.length;
  useEffect(() => rememberNonSettings(location.hash), [r]);
  const inProject = r.name === 'project' || r.name === 'clip';
  const nav = (to: Route, key: MessageKey, on: boolean, icon: React.ReactNode, testId: string, count?: React.ReactNode) => (
    <NavLink to={to} on={on} icon={icon} label={t(key)} count={count} testId={testId} />
  );
  if (r.name === 'focus') return <Focus key={r.id} id={r.id} />;
  // Settings opens inside the same shell: the app sidebar stays, its sections are a second column
  const inSettings = r.name === 'settings' || r.name === 'aiAccounts';
  return (
    <div inert={tour} data-sidebar={collapsed ? 'hidden' : 'visible'} className={`v4 app ${r.name === 'clip' || r.name === 'studio' || (inSettings && compact && !tour) ? 'rail' : ''}`}>
      <nav id="app-navigation" className="side" aria-label={t('nav.main')}>
        {!collapsed && toggle}
        {/* solo creator first: the app itself, no workspace / account switcher */}
        <div className="brand" title={t('app.name')} data-testid="app-brand">
          <BrandSymbol size={30} />
          <BrandWordmark height={17} />
          {getLang() === 'zh-CN' ? <span className="zh" aria-hidden="true">千剪</span> : null}
          <span className="sr">{t('app.name')}</span>
        </div>
        {/* Home is the landing: start something (the composer, Create's starts) and what needs doing next; Create's
            pages (#/create/...) live under it. One list for every video: it opens on Needs you while something
            waits for her (the badge says how many), else on everything (the Inbox is that list's filter; without the
            Studio the item opens All projects and #/inbox stays the Inbox page) */}
        <div className="side-heading">{t('nav.workspace')}</div>
        {nav({ name: 'home' }, 'nav.home', r.name === 'home' || r.name === 'create', <HomeIcon className="ico" />, 'nav-home')}
        {nav({ name: 'source-review' }, 'sr.title', r.name === 'source-review', <Scissors className="ico" />, 'nav-review')}
        {nav(
          studioOn && nIn > 0 ? { name: 'inbox' } : { name: 'projects' },
          'nav.projects',
          r.name === 'projects' || r.name === 'inbox' || inProject || r.name === 'studio',
          <LayoutGrid className="ico" />,
          'nav-projects',
          nIn > 0 ? <span id="nav-projects-count" className="count you" data-testid="inbox-badge">{nIn}</span> : running > 0 ? <span id="nav-projects-count" className="count run" data-testid="running-badge">{running}</span> : null,
        )}
        <div className="side-heading">{t('nav.distribution')}</div>
        {nav({ name: 'calendar' }, 'nav.publishTop', r.name === 'calendar' || r.name === 'publish' || r.name === 'channels' || r.name === 'postNow', <Calendar className="ico" />, 'nav-publish')}
        {nav({ name: 'numbers' }, 'nav.numbers', r.name === 'numbers', <BarChart3 className="ico" />, 'nav-numbers')}
        <div className="grow" />
        <UpdatePill />
        {nav({ name: 'settings' }, 'nav.settings', inSettings, <SettingsIcon className="ico" />, 'nav-settings')}
        <div className="eng" role="status" data-testid="engine-status" data-mode={error ? 'down' : (info?.mode ?? 'starting')}>
          {error ? (
            <>
              <i className="dot error" /> {t('engine.down')}
            </>
          ) : info ? (
            <>
              {/* no "demo mode" in the product: the fake engine exists for the test harness only (data-mode says which) */}
              <i className="dot done" /> {t('engine.ready')}
            </>
          ) : (
            <>
              <i className="dot" /> {t('engine.starting')}
            </>
          )}
        </div>
      </nav>
      {collapsed && <div className="sidebar-handle">{toggle}</div>}
      <main className="main">
        {inSettings ? (
          // Settings works with the engine down (that is where she fixes it), without the banners above
          <SettingsShell section={r.name === 'aiAccounts' ? 'ai' : r.name === 'settings' ? r.section ?? 'general' : 'general'} sub={r.name === 'aiAccounts' ? r.focus : r.name === 'settings' ? r.sub : undefined} onChange={onSettings} />
        ) : (
          <>
            <AssetsBanner />
            <UsageAsk />
            {error ? (
              <div className="pg">
                <div className="banner">
                  <i className="dot error" />
                  <div className="sp">
                    <b>{t('engine.down')}</b>
                    <span className="muted">{error}</span>
                  </div>
                  <a className="btn" href={href({ name: 'settings' })}>
                    {t('engine.fix')}
                  </a>
                </div>
              </div>
            ) : (
              <Screen r={r} onSettings={onSettings} />
            )}
          </>
        )}
      </main>
    </div>
  );
}

function Screen({ r, onSettings }: { r: Route; onSettings: (s: SettingsMsg) => void }) {
  switch (r.name) {
    case 'studio':
      return <Studio id={r.id} clip={r.clip} />;
    case 'source-review':
      return <SourceReview />;
    case 'home':
      return <Home />;
    case 'inbox':
      return <InboxScreen />;
    case 'projects':
      return <Projects />;
    case 'project':
      return <Project key={r.id} id={r.id} tab={r.tab ?? 'clips'} />;
    case 'clip':
      return <OutputEditor key={r.id + r.clip} id={r.id} clip={r.clip} />;
    case 'calendar':
      return <CalendarScreen />;
    case 'publish':
      return <Publish key={r.batch} batch={r.batch} />;
    case 'channels':
      return <Channels />;
    case 'postNow':
      return <PostNow key={r.id} id={r.id} />;
    case 'numbers':
      return <Numbers />;
    case 'welcome':
      return <WelcomeAgain />;
    case 'create':
      // Create's own landing is Home's Start from row (#/create = Home, scrolled to it); its pages render here
      return isCreateLanding(r.path) ? <Home startFrom /> : <CreateScreen path={r.path} onSettings={onSettings} />;
    default:
      return null;
  }
}

/** #/welcome (Help › Show the Tour, Settings › General): the tour again, over Home */
function WelcomeAgain() {
  useEffect(() => {
    window.dispatchEvent(new Event(TOUR_EVENT));
    location.hash = '#/';
  }, []);
  return <Home />;
}

const TOUR_EVENT = 'reelfold:tour';

export function App() {
  const [ready, setReady] = useState(false);
  const [, force] = useState(0);
  const [settings, setSettings] = useState<SettingsMsg | null>(null);
  const apply = useCallback((s: SettingsMsg) => {
    setLang(s.lang);
    setPrefs(s);
    setCreatePrefs(s);
    setStudioPrefs(s);
    setArtPref(s.background);
    applyTheme(s.theme as ThemePref, document.documentElement, (s.accent ?? 'teal') as AccentName);
    setSettings(s);
    force((n) => n + 1);
  }, []);
  useEffect(() => {
    window.desk
      .getSettings()
      .then(apply)
      .finally(() => setReady(true));
  }, [apply]);
  // "Match system": follow the macOS appearance while the app is open
  useEffect(() => {
    if (settings?.theme !== 'system' || !window.matchMedia) return;
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const on = () => applyTheme('system', document.documentElement, (settings.accent ?? 'teal') as AccentName);
    mq.addEventListener('change', on);
    on(); // Reconcile an appearance change that happened before the effect subscribed.
    return () => mq.removeEventListener('change', on);
  }, [settings?.theme, settings?.accent]);
  const onTheme = useCallback((theme: ThemePref) => void window.desk.setSettings({ theme }).then(apply), [apply]);
  const onLang = useCallback((l: string) => void window.desk.setSettings({ lang: normalizeLang(l) }).then(apply), [apply]);
  const [replay, setReplay] = useState(false);
  useEffect(() => {
    const on = () => setReplay(true);
    window.addEventListener(TOUR_EVENT, on);
    return () => window.removeEventListener(TOUR_EVENT, on);
  }, []);
  if (!ready) return null;
  // first open: the real app underneath, the setup card and the tour on top (screens/FirstRun.tsx)
  const first = !!settings && !settings.firstRunDone;
  return (
    <EngineProvider>
      <HistoryProvider>
        <InboxProvider>
          <StudioProvider>
            <UiProvider theme={settings?.theme ?? 'notebook-light'} onTheme={onTheme} onLang={onLang}>
              <UpdateProvider>
                <Shell tour={first || replay} key={settings?.lang} onSettings={apply} />
                {!first && !replay && <SupportLayer key={`sup-${settings?.lang}`} />}
                <ImportHost />
                {settings && (first || replay) && (
                  <FirstRun
                    settings={settings}
                    replay={!first}
                    onDone={(s) => {
                      if (s.firstRunDone) setReplay(false);
                      apply(s);
                    }}
                  />
                )}
              </UpdateProvider>
            </UiProvider>
          </StudioProvider>
        </InboxProvider>
      </HistoryProvider>
    </EngineProvider>
  );
}
