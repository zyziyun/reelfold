// App-wide preferences the screens read without prop drilling (set by App whenever settings load or change).
// askAiEdits = Settings -> "Ask before applying AI edits": the editor's AI changes wait for Apply (default off).
import { useSyncExternalStore } from 'react';

let askAi = false;
const subs = new Set<() => void>();

export function setPrefs(p: { askAiEdits?: boolean }) {
  const b = !!p.askAiEdits;
  if (b === askAi) return;
  askAi = b;
  for (const f of subs) f();
}

export function askAiEdits(): boolean {
  return askAi;
}

function sub(f: () => void) {
  subs.add(f);
  return () => {
    subs.delete(f);
  };
}

export function useAskAiEdits(): boolean {
  return useSyncExternalStore(sub, () => askAi);
}
