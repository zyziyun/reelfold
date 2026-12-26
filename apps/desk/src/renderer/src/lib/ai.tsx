// Shared AI accounts state for the renderer: the routes (which provider each task uses) and the last provider
// status, kept in one small store so the settings page, the 让 AI 改 chip and the composer chip agree.
import { useEffect, useSyncExternalStore } from 'react';
import { availableProviders, changePrimary, effective, type AiRoutes, type AiTask, type AuthRow, type AuthStatusMsg, type ProviderId, type Region, type RouteChoice } from '../../../shared/aiRoutes';
import type { AiRoutesMsg } from '../../../shared/deskApi';
import { modelsOf, withModel, withProviderModel, type ModelInfo, type ModelsMsg } from '../../../shared/aiModels';

interface State {
  routes: AiRoutesMsg | null;
  status: AuthStatusMsg | null;
  checking: boolean;
  /** the models each provider can use (vstudio.llm models) */
  models: ModelsMsg | null;
  updating: string[];
}

// The quick auth check skips local servers and reports agents as installed. Their
// model-list response already contains the result of a real, prompt-free connection.
let rawStatus: AuthStatusMsg | null = null;
function resolvedStatus(status: AuthStatusMsg | null, models: ModelsMsg | null): AuthStatusMsg | null {
  if (!status || !models) return status;
  const providers = status.providers.map((row): AuthRow => {
    const catalog = models.providers.find(m => m.provider === row.provider);
    if (row.provider === 'ollama' && catalog) {
      const ids = catalogOf('ollama').map(m => m.id);
      if (catalog.source !== 'server') return { ...row, state: 'server-down', ready: false, models: [] };
      return { ...row, state: ids.length ? 'ready' : 'no-models', ready: !!ids.length, models: ids };
    }
    if (catalog?.source === 'server' && row.kind === 'local' && catalog.models.length) {
      return { ...row, state: 'ready', ready: true, models: catalog.models.map(m => m.id) };
    }
    if (row.state === 'installed' && catalog?.source === 'agent') {
      return { ...row, state: 'logged-in', ready: true, verified: true, models: catalog.models.map(m => m.id) };
    }
    if (row.state === 'installed' && catalog?.problem?.code.startsWith('agent-')) {
      const issue = catalog.problem.params?.issue;
      return { ...row, ready: false, state: issue === 'sign-in' ? 'not-logged-in' : 'error',
        issue: issue === 'sign-in' || issue === 'region' || issue === 'timeout' || issue === 'update' ? issue : 'error' };
    }
    return row;
  });
  return { ...status, providers };
}

let state: State = { routes: null, status: null, checking: false, models: null, updating: [] };
const subs = new Set<() => void>();
function set(patch: Partial<State>) {
  if (patch.status !== undefined) rawStatus = patch.status;
  state = { ...state, ...patch };
  if (patch.status !== undefined || patch.models !== undefined || patch.routes !== undefined) state.status = resolvedStatus(rawStatus, state.models);
  subs.forEach((f) => f());
}
const subscribe = (f: () => void) => {
  subs.add(f);
  return () => subs.delete(f);
};

let routesLoading: Promise<void> | null = null;
let listening = false;
function ensureRoutes() {
  if (!listening && window.desk?.on) {
    listening = true;
    window.desk.on('ai:routes', (m) => set({ routes: m as AiRoutesMsg }));
  }
  if (state.routes || routesLoading || !window.desk?.ai) return;
  routesLoading = window.desk.ai
    .routes()
    .then((r) => { if (!state.routes) set({ routes: r }); })
    .catch(() => undefined)
    .finally(() => {
      routesLoading = null;
    });
}

/** Ask main for the status (cached there unless refresh). probe=false: no claude round-trip. */
export async function refreshStatus(opts: { refresh?: boolean; probe?: boolean; providers?: string[] } = {}) {
  if (!window.desk?.ai) return;
  set({ checking: true });
  try {
    set({ status: await window.desk.ai.status(opts) });
  } finally {
    set({ checking: false });
  }
}

export async function saveRoutes(r: AiRoutes | null) {
  set({ routes: await window.desk.ai.setRoutes(r) });
}

/** Switch one task (or the default) to a provider; null = follow the default again. Explicit, persisted. */
export async function switchProvider(task: AiTask | 'default', provider: ProviderId | 'none' | null) {
  const cur = state.routes?.routes;
  if (!cur) return;
  const next: AiRoutes = { ...cur, default: { ...cur.default }, tasks: { ...cur.tasks } };
  if (task === 'default') {
    if (!provider) return;
    next.default = changePrimary(cur.default, provider);
  } else if (!provider) {
    delete next.tasks[task];
  } else {
    const base: RouteChoice = effective(cur, task);
    next.tasks[task] = { provider, model: provider === base.provider ? base.model : null, fallback: base.fallback.filter((x) => x !== provider) };
  }
  await saveRoutes(next);
}

const pending = new Map<string, Promise<void>>();
const checked = new Map<string, number>();
const subscriptions = ['codex', 'claude-code', 'gemini-cli', 'antigravity'];

/** Give each login its own request. Slow agents must not hold up the primary model picker.
 * A new login can supersede an in-flight read. Only the latest request for each provider may publish. */
export async function loadModels(opts: { refresh?: boolean; providers?: string[]; invalidate?: boolean } = {}) {
  if (!window.desk?.ai?.models) return null;
  const ids = availableProviders().filter(p => !opts.providers || opts.providers.includes(p));
  const waits = new Set<Promise<void>>();
  const needed = ids.filter(p => {
    const active = pending.get(p);
    if (active && !opts.invalidate) {
      waits.add(active);
      return false;
    }
    return opts.refresh || Date.now() - (checked.get(p) ?? 0) > 60_000;
  });
  const groups = [
    ...needed.filter(p => subscriptions.includes(p)).map(p => [p]),
    needed.filter(p => p === 'ollama'),
    needed.filter(p => p !== 'ollama' && !subscriptions.includes(p)),
  ];
  for (const providers of groups) {
    if (!providers.length) continue;
    const job = window.desk.ai.models({ refresh: true, providers }).catch(() => null).then(result => {
      const current = providers.filter(p => pending.get(p) === job);
      if (!current.length) return;
      const rows = (state.models?.providers ?? []).filter(r => !current.some(p => p === r.provider));
      for (const p of current) {
        pending.delete(p);
        checked.set(p, Date.now());
        rows.push(result?.providers.find(r => r.provider === p) ?? { provider: p, source: 'unavailable', models: [] });
      }
      set({ models: { providers: rows, at: Date.now(), error: result?.error }, updating: [...pending.keys()] });
    });
    for (const p of providers) pending.set(p, job);
    waits.add(job);
  }
  if (needed.length) {
    const models = opts.invalidate && state.models
      ? { ...state.models, providers: state.models.providers.filter(r => !needed.some(p => p === r.provider)) }
      : state.models;
    set({ updating: [...pending.keys()], models });
  }
  await Promise.all(waits);
  return state.models;
}

export function refreshAccounts(providers?: string[], invalidate = false) {
  return Promise.all([
    refreshStatus({ refresh: true, probe: false, providers }),
    loadModels({ refresh: true, providers, invalidate }),
  ]);
}

export function catalogOf(p: string): ModelInfo[] {
  const list = modelsOf(state.models, p);
  const allowed = state.routes?.routes.ollamaModels;
  return p === 'ollama' && allowed ? list.filter(m => allowed.includes(m.id)) : list;
}

/** She picked a model (the chip, /model, Settings' current AI): that provider's model for every job, and the job
 * (or the default) runs on that provider. null = the CLI's / provider's own default. Saved; the engine reads it on
 * its next call. */
export async function pickModel(task: AiTask | 'default', provider: ProviderId, model: string | null) {
  const cur = state.routes?.routes;
  if (!cur) return;
  await saveRoutes(withModel(cur, task, provider, model));
}

/** A provider's model for every job that uses it (Settings › AI rows: Codex as the fallback). */
export async function setProviderModel(provider: ProviderId, model: string | null) {
  const cur = state.routes?.routes;
  if (!cur) return;
  await saveRoutes(withProviderModel(cur, provider, model));
}

/** The endpoint (mainland China / international) of a provider that has both: every job that uses it. */
export async function setRegion(provider: ProviderId, region: Region) {
  const cur = state.routes?.routes;
  if (!cur) return;
  const regions = { ...(cur.regions ?? {}) };
  if (region === 'cn') delete regions[provider];
  else regions[provider] = region;
  const next: AiRoutes = { ...cur };
  if (Object.keys(regions).length) next.regions = regions;
  else delete next.regions;
  await saveRoutes(next);
}

export function useAi() {
  const s = useSyncExternalStore(subscribe, () => state);
  useEffect(() => {
    ensureRoutes();
  }, []);
  return s;
}

export function rowOf(status: AuthStatusMsg | null, p: string | null | undefined): AuthRow | undefined {
  return status?.providers.find((r) => r.provider === p);
}

/** The store as it is now (outside React: the /model command). */
export function aiState(): Readonly<State> {
  return state;
}

/** The routes, loaded if nobody has asked yet. */
export async function routesNow(): Promise<AiRoutesMsg | null> {
  if (state.routes) return state.routes;
  ensureRoutes();
  await routesLoading;
  return state.routes;
}

/** test hook */
export function _resetAiStore() {
  rawStatus = null;
  checked.clear();
  pending.clear();
  state = { routes: null, status: null, checking: false, models: null, updating: [] };
}
