// Settings inside the app shell: the app sidebar stays, the sections are a second column (General / AI / Publishing /
// Advanced with status icons, the version at the bottom), each section a short page of macOS-style rows. Every control
// applies at once; nothing has a Save button.
import { useCallback, useEffect, useRef, useState } from 'react';
import { AudioLines, ChevronDown, CircleAlert, CircleCheck, CircleX, Clapperboard, Music, Send, Settings2, Smartphone, Sparkles, Stamp, Wrench } from 'lucide-react';
import { useExperimental } from '../create';
import { VideoGenSection } from '../create/settings/VideoGenSection';
import type { SettingsMsg } from '../../../shared/deskApi';
import { useUpdate } from '../components/update';
import { t } from '../i18n';
import { useUi } from '../v4/ui';
import { AdvancedSection } from './Advanced';
import { AiSection } from './Ai';
import { GeneralSection } from './General';
import { MusicSection } from './Music';
import { PhoneSection } from './Phone';
import { PublishingSection } from './Publishing';
import { VoiceSection } from './Voice';
import { WatermarkSection } from './Watermark';
import { registerSettingsSection, useSettingsSections, type SettingsCtx, type SettingsSection } from './registry';
import { useAccountsDot, useAdvancedDot, useAiDot } from './status';
import './settings.css';
import { IS_LITE } from '../../../shared/edition';

registerSettingsSection({ id: 'general', group: 'app', order: 10, label: () => t('s2.nav.general'), icon: Settings2, render: (c) => <GeneralSection {...c} />, testId: 'snav-general' });
registerSettingsSection({ id: 'ai', order: 20, label: () => t('s2.nav.ai'), icon: Sparkles, render: (c) => <AiSection key={c.sub ?? ''} {...c} />, useDot: useAiDot, testId: 'snav-ai' });
// Settings › Video generation (the AI-generated series): only with Settings › Advanced › Experimental on
registerSettingsSection({ id: 'video', order: 25, label: () => t('create.set.title'), icon: Clapperboard, render: (c) => <VideoGenSection onSettings={c.onChange} />, useVisible: useExperimental, testId: 'snav-video' });
// the free voices (Chinese: Qwen3-TTS speakers, English: Kokoro) - downloads + samples
registerSettingsSection({ id: 'voice', order: 26, label: () => t('vo.nav'), icon: AudioLines, render: (c) => <VoiceSection {...c} />, testId: 'snav-voice' });
// your handle / logo on every export (engine: vstudio.watermark)
registerSettingsSection({ id: 'watermark', order: 27, label: () => t('wm.nav'), icon: Stamp, render: () => <WatermarkSection />, testId: 'snav-watermark' });
// the CC0 music library: listen, favourite, never use (engine: vstudio.music)
registerSettingsSection({ id: 'music', order: 28, label: () => t('mu.nav'), icon: Music, render: () => <MusicSection />, testId: 'snav-music' });
registerSettingsSection({ id: 'accounts', group: 'connections', order: 30, label: () => t('s2.nav.accounts'), icon: Send, render: (c) => <PublishingSection {...c} />, useDot: useAccountsDot, testId: 'snav-accounts' });
// the phone companion: watch and control runs from a paired phone (main/companion)
registerSettingsSection({ id: 'phone', group: 'connections', order: 35, label: () => t('ph.nav'), icon: Smartphone, render: () => <PhoneSection />, testId: 'snav-phone' });
registerSettingsSection({ id: 'advanced', group: 'app', order: 90, label: () => t('s2.nav.advanced'), icon: Wrench, render: (c) => <AdvancedSection {...c} />, useDot: useAdvancedDot, testId: 'snav-advanced' });

const groups = ['app', 'tools', 'connections'] as const;

const BACK = 'set.back';

/** Remember where she came from (Back to Reelfold returns there). Called by the router listener in App. */
export function rememberNonSettings(hash: string) {
  if (!hash.startsWith('#/settings') && !hash.startsWith('#/welcome')) {
    try {
      sessionStorage.setItem(BACK, hash || '#/');
    } catch {
      /* private mode */
    }
  }
}

function NavItem({ s, on }: { s: SettingsSection; on: boolean }) {
  const dot = s.useDot?.() ?? null;
  const visible = s.useVisible?.() ?? true;
  if (!visible) return null;
  const Icon = s.icon;
  const StatusIcon = dot === 'ok' ? CircleCheck : dot === 'warn' ? CircleAlert : CircleX;
  const hint = s.id === 'general' ? t('s2.find.general') : s.id === 'advanced' ? t('s2.find.advanced') : null;
  return (
    <a href={`#/settings/${s.id}`} className={`nav ${on ? 'on' : ''}`} aria-current={on ? 'page' : undefined} data-testid={s.testId ?? `snav-${s.id}`} data-dot={dot ?? ''}>
      <Icon className="ico" />
      <span className="label">{s.label()}{hint && <small>{hint}</small>}</span>
      {dot && (
        <span className={`s2-health ${dot}`} title={t(`s2.health.${dot}`)} role="img" aria-label={t(`s2.health.${dot}`)}>
          <StatusIcon size={16} aria-hidden />
        </span>
      )}
    </a>
  );
}

function VersionLine() {
  const c = useUpdate();
  const u = c?.u;
  const restart = c?.restart;
  const state = u?.state === 'none' ? t('s2.upToDate') : u?.state === 'ready' ? t('s2.updateReady') : u?.state === 'downloading' ? t('s2.updating', { percent: u.percent ?? 0 }) : null;
  return (
    <div className="s2-version" data-testid="settings-version">
      {t('s2.version', { version: __APP_VERSION__ })}
      {IS_LITE && ` · ${t('lite.name')} · ${t('lite.updates')}`}
      {state && ` · ${state}`}
      {u?.state === 'ready' && restart && (
        <button className="s2-link" onClick={restart} data-testid="settings-version-restart">
          {t('upd.restart')}
        </button>
      )}
    </div>
  );
}

/** A section behind a flag that is off shows the first section instead. */
function Body({ s, fallback, ctx }: { s: SettingsSection; fallback: SettingsSection; ctx: SettingsCtx }) {
  const visible = s.useVisible?.() ?? true;
  const cur = visible ? s : fallback;
  return (
    <div key={cur.id} className="scroll" data-testid={`settings-${cur.id}-page`}>
      {cur.render(ctx)}
    </div>
  );
}

export function SettingsShell({ section, sub, onChange }: { section: string; sub?: string; onChange: (s: SettingsMsg) => void }) {
  const ui = useUi();
  const sections = useSettingsSections();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButton = useRef<HTMLButtonElement>(null);
  const closeMenu = () => {
    if (menuOpen) menuButton.current?.focus();
    setMenuOpen(false);
  };
  const [s, setS] = useState<SettingsMsg | null>(null);
  useEffect(() => {
    void window.desk.getSettings().then(setS);
  }, []);
  const save = useCallback<SettingsCtx['save']>(
    async (patch) => {
      try {
        const next = await window.desk.setSettings(patch);
        setS(next);
        onChange(next);
        return next;
      } catch (e) {
        ui.toast((e as Error).message.replace(/^Error invoking remote method '[^']+': (Error: )?/, ''), { error: true });
        return null;
      }
    },
    [onChange, ui],
  );
  const change = useCallback(
    (next: SettingsMsg) => {
      setS(next);
      onChange(next);
    },
    [onChange],
  );
  const cur = sections.find((x) => x.id === section) ?? sections[0];
  return (
    <div className="s2 s2-embed" data-testid="settings-shell">
      <button className="s2-menu" ref={menuButton} aria-controls="settings-sections" aria-expanded={menuOpen}
        onClick={() => setMenuOpen(!menuOpen)} onKeyDown={(e) => { if (e.key === 'Escape') closeMenu(); }}>
        {t('s2.title')} · {cur?.label()} <ChevronDown className="ico" aria-hidden />
      </button>
      <nav id="settings-sections" className="s2-nav" onKeyDown={(e) => { if (e.key === 'Escape') closeMenu(); }}
        onClick={(e) => { if ((e.target as Element).closest('a')) closeMenu(); }} aria-label={t('s2.title')} data-testid="settings-nav">
        <h2 className="s2-navtitle">{t('s2.title')}</h2>
        {groups.map((group) => (
          <div className="s2-category" key={group} role="group" aria-labelledby={`s2-${group}`}>
            <h3 id={`s2-${group}`}>{t(`s2.group.${group}`)}</h3>
            {sections.filter((x) => (x.group ?? 'tools') === group).map((x) => (
              <NavItem key={x.id} s={x} on={x.id === cur?.id} />
            ))}
          </div>
        ))}
        <div className="grow" />
        <VersionLine />
      </nav>
      <div className="s2-main">
        {s && cur ? <Body s={cur} fallback={sections[0]} ctx={{ settings: s, save, onChange: change, sub }} /> : null}
      </div>
    </div>
  );
}
