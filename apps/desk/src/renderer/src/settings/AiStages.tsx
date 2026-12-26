import { useState } from 'react';
import { ArrowLeftRight } from 'lucide-react';
import {
  STAGES,
  availableProviders,
  agentIssue,
  issuePill,
  changePrimary,
  effective,
  offerable,
  pill,
  providerName,
  stageChoice,
  withStage,
  type AiRoutes,
  type ProviderId,
  type RouteChoice,
  type Stage,
} from '../../../shared/aiRoutes';
import { CAPS } from '../../../shared/edition';
import { t, tk } from '../i18n';
import { modelItems } from '../v4/AiChip';
import { rowOf, saveRoutes, useAi } from '../lib/ai';
import { useUi } from '../v4/ui';
import { errText } from '../v4/msg';
import { VisionPicker } from './LocalModels';
import { Group, Row } from './kit';

const recognizers = { mlx: 'MLX Whisper', faster: 'faster-whisper' } satisfies Record<NonNullable<AiRoutes['dictation']>, string>;

export function AiStages({ routes }: { routes: AiRoutes }) {
  const ui = useUi();
  const { status, models: catalogs } = useAi();
  const [saving, setSaving] = useState(false);
  async function save(next: AiRoutes) {
    setSaving(true);
    try {
      await saveRoutes(next);
      ui.toast(t('aiacc.saved'));
    } catch (e) {
      ui.toast(errText(e), { error: true });
    } finally {
      setSaving(false);
    }
  }
  const name = (p: RouteChoice['provider']) => (p === 'none' ? t('aiacc.none') : providerName(p));
  const chain = (c: RouteChoice) => [c.provider, ...c.fallback].map(name).join(' → ');
  const overrides = Object.keys(routes.tasks).length;
  function routing(stage: Stage | 'default') {
    const raw = stage === 'default' ? routes.default : stageChoice(routes, stage);
    const mixed = raw === 'mixed';
    const current = typeof raw === 'string' ? routes.default : raw;
    const primary = current.provider;
    const backup = current.fallback[0];
    const models =
      stage !== 'default' && !mixed && primary !== 'none'
        ? modelItems(primary, current.model ?? null).filter((m) => m.id)
        : [];
    const title = t(`aiacc.stage.${stage}`);
    const options = availableProviders().filter(
      (p) => offerable(p, rowOf(status, p), primary) || current.fallback.includes(p),
    );
    const option = (p: ProviderId) => {
      const row = rowOf(status, p);
      const issue = agentIssue(row, catalogs?.providers.find(x => x.provider === p)?.problem);
      return (
        <option key={p} value={p}>
          {name(p)}
          {issue ? ' · ' + tk(issuePill(issue).key) : row && !row.ready ? ' · ' + tk(pill(row).key) : ''}
        </option>
      );
    };
    const update = (choice: RouteChoice | null) => {
      if (stage === 'default') {
        if (choice) void save({ ...routes, default: choice });
      } else void save(withStage(routes, stage, choice));
    };
    return (
      <div className="s2-row ai-stage" key={stage}>
        <div className="s2-rtext">
          <div className="s2-rlabel">{title}</div>
          <div className="s2-rhint">{mixed ? t('aiacc.stage.mixed') : chain(current)}</div>
          {stage !== 'default' && !mixed && primary !== 'none' && (models.length > 0 || current.model) && (
            <select
              className="ai-inline-model"
              aria-label={title + ' · ' + t('mdl.label')}
              data-testid={'stage-' + stage + '-model'}
              disabled={saving}
              value={current.model ?? ''}
              onChange={(e) => update({ ...current, model: e.target.value || null })}
            >
              <option value="">
                {t('mdl.label')} · {routes.models?.[primary] ?? t('aiacc.followDefault')}
              </option>
              {current.model && !models.some((m) => m.id === current.model) && (
                <option value={current.model}>{t('mdl.unlisted', { model: current.model })}</option>
              )}
              {models.map((m) => (
                <option key={m.id} value={m.id!}>
                  {m.label.replace(/^✓ /, '')}
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="ai-pickers">
          <select
            className="s2-select"
            aria-label={title + ' · ' + t('aiacc.stage.first')}
            data-testid={'stage-' + stage + '-primary'}
            value={typeof raw === 'string' ? raw : primary}
            disabled={saving}
            onChange={(e) => {
              const value = e.target.value;
              update(
                value === 'inherit'
                  ? null
                  : changePrimary(
                      mixed ? { provider: 'none', fallback: [] } : current,
                      value as RouteChoice['provider'],
                    ),
              );
            }}
          >
            {mixed && (
              <option value="mixed" disabled>
                {t('aiacc.stage.mixed')}
              </option>
            )}
            {stage !== 'default' && <option value="inherit">{t('aiacc.followDefault')}</option>}
            {options.map(option)}
            <option value="none">{t('aiacc.none')}</option>
          </select>
          <button
            type="button"
            className="btn ghost icon"
            disabled={saving || mixed || !backup || primary === 'none'}
            title={t('aiacc.stage.swap')}
            aria-label={title + ' · ' + t('aiacc.stage.swap')}
            data-testid={'stage-' + stage + '-swap'}
            onClick={() => update(changePrimary(current, backup))}
          >
            <ArrowLeftRight className="ico" />
          </button>
          <select
            className="s2-select"
            aria-label={title + ' · ' + t('aiacc.fallbacks')}
            data-testid={'stage-' + stage + '-backup'}
            disabled={saving || mixed || primary === 'none'}
            value={mixed ? '' : (backup ?? '')}
            onChange={(e) => {
              const p = e.target.value as ProviderId | '';
              update({ ...current, fallback: p ? [p, ...current.fallback.slice(1).filter((x) => x !== p)] : [] });
            }}
          >
            <option value="">{mixed ? '—' : t('aiacc.stage.noBackup')}</option>
            {options.filter((p) => p !== primary).map(option)}
          </select>
        </div>
      </div>
    );
  }
  const edit = effective(routes, 'edit');
  const cli = ['codex', 'claude-code'];
  const canShare = CAPS.cliLogins && cli.includes(edit.provider);
  const targets = [edit.provider, ...edit.fallback]
    .filter((p) => cli.includes(p))
    .map(name)
    .join(' → ');
  return (
    <>
      <Group
        title={t('aiacc.stage.title')}
        testId="ai-stages"
        action={
          <button
            className="s2-link"
            disabled={saving || !overrides}
            data-testid="stage-unify"
            onClick={() => {
              if (window.confirm(t('aiacc.stage.replace', { chain: chain(routes.default) })))
                void save({ ...routes, tasks: {} });
            }}
          >
            {t('aiacc.stage.all')}
          </button>
        }
      >
        <div className="ai-key s2-rhint">
          <span>{t('aiacc.stage.first')}</span>
          <span>{t('aiacc.fallbacks')}</span>
        </div>
        {routing('default')}
        {(Object.keys(STAGES) as Stage[]).map(routing)}
      </Group>
      <Group title={t('aiacc.stage.media')}>
        <Row label={t('aiacc.stage.mic')} hint={t('aiacc.stage.micHint')}>
          <select
            className="s2-select"
            data-testid="ai-dictation"
            aria-label={t('aiacc.stage.mic')}
            disabled={saving}
            value={routes.dictation ?? ''}
            onChange={(e) =>
              void save({ ...routes, dictation: (e.target.value || undefined) as AiRoutes['dictation'] })
            }
          >
            <option value="">{t('aiacc.stage.auto')}</option>
            {Object.entries(recognizers).map(([id, label]) => (
              <option key={id} value={id}>{label}</option>
            ))}
          </select>
        </Row>
        <Row label={t('vo.nav')} hint={t('mdl.voice')}>
          <a className="s2-link" href="#/settings/voice" data-testid="ai-voice">{t('vo.nav')} →</a>
        </Row>
        <Row
          label={t('aiacc.stage.frames')}
          hint={
            routes.vision === 'edit'
              ? canShare
                ? t('aiacc.stage.share', { chain: targets })
                : t('aiacc.stage.unsupported')
              : t('aiacc.stage.local')
          }
        >
          <select
            className="s2-select"
            aria-label={t('aiacc.stage.frames')}
            data-testid="ai-vision"
            disabled={saving}
            value={routes.vision ?? ''}
            onChange={(e) => {
              const vision = (e.target.value || undefined) as AiRoutes['vision'];
              if (vision === 'edit' && !window.confirm(t('aiacc.stage.share', { chain: targets }))) return;
              void save({ ...routes, vision });
            }}
          >
            <option value="">{t('aiacc.stage.off')}</option>
            {CAPS.cliLogins && (
              <option value="edit" disabled={!canShare}>
                {t('aiacc.stage.followEdit')}
              </option>
            )}
            <option value="ollama">{providerName('ollama')}</option>
          </select>
        </Row>
        {routes.vision === 'ollama' && <VisionPicker routes={routes} save={save} saving={saving} />}
      </Group>
    </>
  );
}
