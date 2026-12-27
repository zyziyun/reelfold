// Settings › General: one status line with one action, Appearance (language, theme, accent), How you work
// (new projects, platforms, watched folders, AI edits in the editor), Updates, and the privacy line. Tidy-up lives in
// Settings › Advanced (WorkflowGroup below).
import { ARTS } from '../lib/art';
import { useState } from 'react';
import { AlertTriangle, Check, Lock, XCircle } from 'lucide-react';
import { LANGS, LOCALES, fmtList, t, tk } from '../i18n';
import { platformName } from '../lib/platformName';
import { useEngine } from '../lib/engine';
import { useHistory } from '../lib/history';
import { WatchFoldersField } from '../components/WatchFolders';
import { UsageSettingsGroup } from '../components/UsageConsent';
import { LiteCard } from '../components/Lite';
import { UpdateSettingsGroup } from '../components/update';
import { IS_LITE } from '../../../shared/edition';
import { PLATFORM_CHOICES, PlatformToggles } from './platformChoices';
import { Group, Page, Row, Segmented, Sheet, Swatches, Toggle } from './kit';
import type { SettingsCtx } from './registry';
import { useStatus } from './status';
import { orderPlatforms } from '../../../shared/platforms';

function Summary() {
  const st = useStatus();
  const Icon = st.tone === 'ok' ? Check : st.tone === 'error' ? XCircle : AlertTriangle;
  return (
    <div className={`s2-status ${st.tone}`} data-testid="settings-status" data-tone={st.tone}>
      <span className="s2-sicon">
        <Icon className="ico" />
      </span>
      <div className="s2-rtext">
        <b>{st.title}</b>
        <span>{st.body}</span>
      </div>
      {st.action && (
        <button className="btn" onClick={st.action.run} data-testid="settings-status-action">
          {st.action.label}
        </button>
      )}
    </div>
  );
}

export function GeneralSection({ settings: s, save }: SettingsCtx) {
  const { data: hist } = useHistory();
  useEngine();
  const [sheet, setSheet] = useState<'platforms' | 'watch' | 'privacy' | null>(null);
  const watch = hist?.watch ?? [];
  const folderName = (p: string) => p.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || p;
  const pfNames = orderPlatforms(s.defaultPlatforms ?? []).map((id) => (() => { const l = PLATFORM_CHOICES.find((p) => p.id === id)?.label; return l ? tk(l) : platformName(id); })());
  return (
    <Page title={t('s2.nav.general')} lead={t('s2.general.lead')} testId="settings-general">
      <Summary />
      <LiteCard />
      <Group title={t('s2.appearance')} testId="settings-appearance">
        <Row label={t('s2.language')} hint={t('s2.languageHint')}>
          <Segmented label={t('s2.language')} value={s.lang} onChange={(l) => void save({ lang: l })} options={LANGS.map((l) => ({ v: l, label: LOCALES[l].label, testId: `lang-${l}`, lang: LOCALES[l].intl }))} testId="settings-lang" />
        </Row>
        <Row label={t('s2.theme')}>
          <Segmented label={t('s2.theme')}
            value={s.theme}
            onChange={(th) => void save({ theme: th })}
            options={[
              { v: 'notebook-light' as const, label: t('s2.theme.light'), testId: 'theme-light' },
              { v: 'studio-dark' as const, label: t('s2.theme.dark'), testId: 'theme-dark' },
              { v: 'system' as const, label: t('s2.theme.system'), testId: 'theme-system' },
            ]}
          />
        </Row>
        <Row label={t('s2.accent')}>
          <Swatches label={t('s2.accent')}
            value={s.accent ?? 'teal'}
            onChange={(a) => void save({ accent: a })}
            options={[
              { v: 'teal' as const, color: 'var(--hue-teal)', label: t('set.accent.teal') },
              { v: 'red' as const, color: 'var(--hue-red)', label: t('set.accent.red') },
            ]}
          />
        </Row>
        {ARTS.length > 0 && (
          <Row label={t('s2.bg')} hint={t('s2.bgHint')}>
            <BackgroundPicker value={s.background ?? 'rotate'} onChange={(v) => void save({ background: v })} />
          </Row>
        )}
        <Row label={t('s2.tour')} hint={t('s2.tourHint')}>
          <button className="s2-link" onClick={() => (location.hash = '#/welcome')} data-testid="settings-tour">
            {t('s2.tour.open')}
          </button>
        </Row>
      </Group>
      <Group title={t('s2.work')} testId="settings-work">
        <Row label={t('ap.setting')} hint={s.autopilot === false ? t('ap.settingAskHint') : t('ap.settingAutoHint')}>
          <Segmented label={t('ap.setting')}
            value={s.autopilot === false ? 'ask' : 'auto'}
            onChange={(v) => void save({ autopilot: v === 'auto' })}
            options={[
              { v: 'auto' as const, label: t('ap.auto'), testId: 'mode-auto' },
              { v: 'ask' as const, label: t('ap.ask'), testId: 'mode-ask' },
            ]}
            testId="settings-autopilot"
          />
        </Row>
        <Row label={t('s2.platformsNew')}>
          <span className="s2-val">{fmtList(pfNames)}</span>
          <button className="s2-link" onClick={() => setSheet('platforms')} data-testid="change-platforms">
            {t('s2.change')}
          </button>
        </Row>
        <Row label={t('s2.watch')} hint={t('s2.watchHint')}>
          <span className="s2-val" title={watch.join('\n')}>
            {watch.length ? fmtList(watch.map(folderName)) : t('s2.watchNone')}
          </span>
          <button className="s2-link" onClick={() => setSheet('watch')} data-testid="change-watch">
            {t('s2.change')}
          </button>
        </Row>
        <Row label={t('fs.set.askAi')} hint={t('fs.set.askAiHint')}>
          <Toggle checked={!!s.askAiEdits} onChange={(v) => void save({ askAiEdits: v })} label={t('fs.set.askAi')} testId="ask-ai-edits-toggle" />
        </Row>
      </Group>
      {!IS_LITE && <UpdateSettingsGroup version={__APP_VERSION__} />}
      <UsageSettingsGroup settings={s} save={save} />
      <p className="s2-foot" data-testid="settings-privacy">
        <Lock className="ico" />
        {t('s2.privacyLine')}
        <button className="s2-link" onClick={() => setSheet('privacy')}>
          {t('s2.privacyMore')}
        </button>
      </p>
      {sheet === 'platforms' && (
        <Sheet title={t('s2.platformsNew')} onClose={() => setSheet(null)} footer={<button className="btn primary" onClick={() => setSheet(null)}>{t('s2.done')}</button>}>
          <PlatformToggles value={s.defaultPlatforms ?? []} onChange={(v) => v.length && void save({ defaultPlatforms: v })} />
        </Sheet>
      )}
      {sheet === 'watch' && (
        <Sheet title={t('s2.watch')} onClose={() => setSheet(null)}>
          <p className="s2-rhint">{t('s2.watchHint')}</p>
          {IS_LITE && <p className="s2-rhint">{t('lite.watchHint')}</p>}
          <WatchFoldersField />
        </Sheet>
      )}
      {sheet === 'privacy' && (
        <Sheet title={t('settings.privacy')} onClose={() => setSheet(null)}>
          <p className="s2-prose">{t('settings.privacyBody')}</p>
          {IS_LITE && <p className="s2-prose">{t('settings.privacyLite')}</p>}
        </Sheet>
      )}
    </Page>
  );
}

const TIDY = [0, 7, 30, 90];

/** Settings › Advanced › Workflow: tidy up raw footage after delivery. */
export function WorkflowGroup({ settings: s, save }: Pick<SettingsCtx, 'settings' | 'save'>) {
  const [custom, setCustom] = useState(false);
  const days = s.cleanupDays ?? 0;
  const tidyValue = custom || !TIDY.includes(days) ? 'custom' : String(days);
  return (
    <Group title={t('s2.adv.workflow')} testId="settings-workflow">
      <Row label={t('s2.tidy')} hint={t('s2.tidyHint')}>
        {tidyValue === 'custom' && (
          <input
            className="input s2-num"
            type="number"
            min={1}
            max={365}
            defaultValue={days || 14}
            placeholder={t('s2.tidy.customPh')}
            aria-label={t('s2.tidy.customPh')}
            onBlur={(e) => {
              const n = Math.max(0, Math.min(365, Math.round(Number(e.target.value) || 0)));
              if (n !== days) void save({ cleanupDays: n });
            }}
            data-testid="tidy-days"
          />
        )}
        <select
          className="s2-select"
          value={tidyValue}
          onChange={(e) => {
            if (e.target.value === 'custom') return setCustom(true);
            setCustom(false);
            void save({ cleanupDays: Number(e.target.value) });
          }}
          aria-label={t('s2.tidy')}
          data-testid="tidy"
        >
          {TIDY.map((n) => (
            <option key={n} value={String(n)}>
              {n ? t('s2.tidy.days', { n }) : t('s2.tidy.never')}
            </option>
          ))}
          <option value="custom">{t('s2.tidy.custom')}</option>
        </select>
      </Row>
    </Group>
  );
}

/** Off, a new image each launch, or one image (thumbnails of the bundled art). */
function BackgroundPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const mode = value === 'off' || value === 'rotate' ? value : 'pick';
  return (
    <div className="s2-bg" data-testid="settings-bg">
      <Segmented label={t('s2.bg')}
        value={mode}
        onChange={(m) => onChange(m === 'pick' ? ARTS[0].id : m)}
        options={[
          { v: 'off' as const, label: t('s2.bg.off'), testId: 'bg-off' },
          { v: 'rotate' as const, label: t('s2.bg.rotate'), testId: 'bg-rotate' },
          { v: 'pick' as const, label: t('s2.bg.fixed'), testId: 'bg-pick' },
        ]}
      />
      {mode === 'pick' && (
        <div className="s2-bg-grid" role="radiogroup" aria-label={t('s2.bg')}>
          {ARTS.map((a, i) => (
            <button key={a.id} role="radio" aria-checked={value === a.id} aria-label={t('s2.bg.pick', { n: i + 1 })} className={value === a.id ? 'on' : ''} onClick={() => onChange(a.id)} data-testid={`bg-${a.id}`}>
              <img src={a.url} alt="" loading="lazy" decoding="async" />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
