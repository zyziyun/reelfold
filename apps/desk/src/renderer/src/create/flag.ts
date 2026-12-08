// The Create page flag (Settings.createPage; DESK_CREATE=1/0 overrides it in main for tests). Off: no nav item, every
// #/create… hash lands on Home, no /api/create call is ever made, and the recorder permissions stay denied.
// The experimental flag (Settings › Advanced › Experimental; DESK_EXPERIMENTAL=1/0 in tests) sits on top of it: only
// then do the AI-generated series formats (sketch, talk show, series ad, product spot), "Write a script", the
// learning workspace start and Settings › Video generation show. Record yourself needs the Create page only.
import { useSyncExternalStore } from 'react';

let on = false;
let local = false;
let exp = false;
const subs = new Set<() => void>();

export function setCreatePrefs(p: { createPage?: boolean; createLocalGen?: boolean; experimental?: boolean }) {
  const next = !!p.createPage;
  const nextLocal = next && !!p.createLocalGen;
  const nextExp = next && !!p.experimental;
  if (next === on && nextLocal === local && nextExp === exp) return;
  on = next;
  local = nextLocal;
  exp = nextExp;
  for (const f of subs) f();
}

export function createEnabled(): boolean {
  return on;
}

export function localGenEnabled(): boolean {
  return local;
}

/** The AI-generated series (Create's formats and script planning): Settings › Advanced › Experimental. */
export function experimentalEnabled(): boolean {
  return exp;
}

function sub(f: () => void) {
  subs.add(f);
  return () => {
    subs.delete(f);
  };
}

export function useCreateEnabled(): boolean {
  return useSyncExternalStore(sub, () => on);
}

export function useExperimental(): boolean {
  return useSyncExternalStore(sub, () => exp);
}
