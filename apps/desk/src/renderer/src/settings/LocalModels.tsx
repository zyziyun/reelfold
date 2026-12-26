import { useState } from 'react';
import { modelsOf, withProviderModel, type ModelInfo } from '../../../shared/aiModels';
import { providerName, type AiRoutes } from '../../../shared/aiRoutes';
import { t } from '../i18n';
import { catalogOf, loadModels, saveRoutes, useAi } from '../lib/ai';
import { errText } from '../v4/msg';
import { useUi } from '../v4/ui';
import { Group, Row, Toggle } from './kit';

type Controls = { routes: AiRoutes; saving: boolean; save: (next: AiRoutes) => Promise<void> };

function Refresh() {
  const { updating } = useAi();
  const busy = updating.includes('ollama');
  return (
    <button className="s2-link" disabled={busy} onClick={() => void loadModels({ refresh: true, providers: ['ollama'] })}>
      {t(busy ? 's2.ai.checking' : 'mdl.refresh')}
    </button>
  );
}

function Picker({ items, selected, label, testId, saving, change }: {
  items: ModelInfo[];
  selected?: string | null;
  label: string;
  testId: string;
  saving: boolean;
  change: (id?: string) => void;
}) {
  const { models, updating } = useAi();
  const loading = !models?.providers.some(p => p.provider === 'ollama') && updating.includes('ollama');
  return (
    <select className="s2-select" style={{ maxWidth: 250 }} data-testid={testId} aria-label={label}
      value={selected ?? ''} disabled={saving || loading || (!items.length && !selected)}
      onChange={event => change(event.target.value || undefined)}>
      <option value="">{loading ? t('s2.ai.checking') : items.length ? t('aiacc.stage.autoModel', { model: items[0].id }) : t('aiacc.stage.noneLocal')}</option>
      {selected && !items.some(m => m.id === selected) && (
        <option value={selected} disabled>{loading ? selected : t('aiacc.stage.unavailable', { model: selected })}</option>
      )}
      {items.map(m => <option key={m.id} value={m.id}>{m.id}</option>)}
    </select>
  );
}

export function VisionPicker({ routes, saving, save }: Controls) {
  const { updating } = useAi();
  const items = catalogOf('ollama').filter(m => m.vision);
  const label = t('aiacc.stage.visionModel');
  return (
    <Row label={label} hint={t(items.length || updating.includes('ollama') ? 'aiacc.stage.visionHint' : 'aiacc.stage.noVision')}>
      <Picker items={items} selected={routes.visionModel} label={label} testId="ai-vision-model"
        saving={saving} change={visionModel => void save({ ...routes, visionModel })} />
      <Refresh />
    </Row>
  );
}

export function LocalModels({ routes }: { routes: AiRoutes }) {
  const { models } = useAi();
  const ui = useUi();
  const [saving, setSaving] = useState(false);
  const installed = modelsOf(models, 'ollama');
  const enabled = routes.ollamaModels ?? installed.map(m => m.id);
  const text = routes.models?.ollama ?? (routes.default.provider === 'ollama' ? routes.default.model : null);
  const pinned = new Set([text, routes.vision === 'ollama' && routes.visionModel,
    ...Object.values(routes.tasks).map(c => c?.provider === 'ollama' && c.model)]);
  const label = t('aiacc.stage.localText');
  async function save(next: AiRoutes) {
    setSaving(true);
    try {
      await saveRoutes(next);
    } catch (e) {
      ui.toast(errText(e), { error: true });
    } finally {
      setSaving(false);
    }
  }
  return (
    <Group title={providerName('ollama')} action={<Refresh />} testId="ollama-models">
      <Row label={label} hint={t('aiacc.stage.eligible')}>
        <Picker items={catalogOf('ollama')} selected={text} label={label} testId="ollama-text-model" saving={saving}
          change={id => void save(withProviderModel(routes, 'ollama', id ?? null))} />
      </Row>
      {routes.vision === 'ollama' && <VisionPicker routes={routes} saving={saving} save={save} />}
      {installed.map(m => (
        <Row key={m.id} label={m.id} hint={[
          t(m.vision ? 'aiacc.stage.visionText' : 'aiacc.stage.textOnly'),
          m.size && (m.size / 1e9).toFixed(1) + ' GB',
          pinned.has(m.id) && enabled.includes(m.id) && t('aiacc.stage.disabledPin'),
        ].filter(Boolean).join(' · ')}>
          <Toggle label={m.id} checked={enabled.includes(m.id)} disabled={saving || (pinned.has(m.id) && enabled.includes(m.id))}
            optimistic={false} onChange={on => void save({ ...routes,
              ollamaModels: on ? [...enabled, m.id] : enabled.filter(id => id !== m.id),
            })} />
        </Row>
      ))}
      {!!installed.length && (
        <Row label={t('aiacc.stage.allLocal')}>
          <Toggle label={t('aiacc.stage.allLocal')} disabled={saving} checked={!routes.ollamaModels} optimistic={false}
            onChange={all => void save({ ...routes, ollamaModels: all ? undefined : installed.map(m => m.id) })} />
        </Row>
      )}
    </Group>
  );
}
