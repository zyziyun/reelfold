// `/model <words>` (lib/modelCmd): her words resolve against the models known now (the built-in Claude list) without
// waiting on the full model lists - a slow probe of every provider (local servers, CLIs) once held `/model 5.5` up
// for 5+ s with nothing on screen; only words that match nothing wait for the lists and try again.
import { describe, expect, it, vi } from 'vitest';

// a fresh store per test (the lists are loaded once per app run)
const fresh = async () => {
  vi.resetModules();
  return (await import('../../src/renderer/src/lib/modelCmd')).soonOrListed;
};

describe('soonOrListed', () => {
  it('answers at once from what is known, never waiting on the lists', async () => {
    const w = globalThis as unknown as { window?: { desk?: unknown } };
    const had = w.window;
    w.window = { desk: { ai: { models: () => new Promise(() => undefined) } } }; // the lists never come
    try {
      const soonOrListed = await fresh();
      const find = vi.fn(() => 'opus-5-5');
      await expect(soonOrListed(find)).resolves.toBe('opus-5-5');
      expect(find).toHaveBeenCalledTimes(1);
    } finally {
      w.window = had;
    }
  });
  it('words that match nothing yet: waits for the lists, then tries again', async () => {
    const w = globalThis as unknown as { window?: { desk?: unknown } };
    const had = w.window;
    let listed = false;
    const models = () => new Promise((r) => setTimeout(() => ((listed = true), r({ providers: [] })), 10));
    w.window = { desk: { ai: { models } } };
    try {
      const soonOrListed = await fresh();
      const find = vi.fn(() => (listed ? 'gpt-6-luna' : null));
      await expect(soonOrListed(find)).resolves.toBe('gpt-6-luna');
      expect(find).toHaveBeenCalledTimes(2);
    } finally {
      w.window = had;
    }
  });
});

it('a login invalidates a slow previous read and never restores it after failure', async () => {
  vi.resetModules();
  const api = await import('../../src/renderer/src/lib/ai');
  const results: ((value: unknown) => void)[] = [];
  const models = () => new Promise(resolve => results.push(resolve));
  vi.stubGlobal('window', { desk: { ai: { models } } });
  try {
    const read = () => api.loadModels({ providers: ['codex'], invalidate: true, refresh: true });
    const answer = (id: string) => ({ providers: [{ provider: 'codex', models: [{ id, label: id }] }] });
    const slow = read();
    const fresh = read();
    results[1](answer('new'));
    await fresh;
    results[0](answer('old'));
    await slow;
    expect(api.catalogOf('codex')[0].id).toBe('new');
    const failed = read();
    expect(api.catalogOf('codex')).toEqual([]);
    results[2]({ providers: [], error: 'timeout' });
    await failed;
    expect(api.catalogOf('codex')).toEqual([]);
  } finally {
    vi.unstubAllGlobals();
  }
});

it('merges prompt-free agent and server results regardless of response order', async () => {
  vi.resetModules();
  const api = await import('../../src/renderer/src/lib/ai');
  const status = async () => ({ providers: [
    { provider: 'antigravity', state: 'installed', ready: true },
    { provider: 'gemini-cli', state: 'installed', ready: true },
    { provider: 'ollama', kind: 'local', state: 'server-down', ready: false },
  ] });
  const models = async () => ({ providers: [
    { provider: 'antigravity', source: 'agent', models: [{ id: 'one' }] },
    { provider: 'gemini-cli', source: 'unavailable', models: [], problem: { code: 'agent-sign-in', params: { issue: 'sign-in' } } },
    { provider: 'ollama', source: 'server', models: [{ id: 'two' }] },
  ] });
  vi.stubGlobal('window', { desk: { ai: { models, status } } });
  try {
    await api.refreshAccounts(['antigravity', 'gemini-cli', 'ollama']);
    await api.refreshStatus({ probe: false });
    expect(api.rowOf(api.aiState().status, 'antigravity')?.state).toBe('logged-in');
    expect(api.rowOf(api.aiState().status, 'gemini-cli')?.ready).toBe(false);
    expect(api.rowOf(api.aiState().status, 'ollama')?.models).toEqual(['two']);
  } finally {
    vi.unstubAllGlobals();
  }
});
