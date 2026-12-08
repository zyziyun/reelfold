// Background art (Settings › General › Background): the shared brand images in packaging/art (art-01.webp ..., and
// manifest.json with tone / focal side / objectPosition / credit per image). Shown only in calm places: the Home header band,
// empty states and the first-open tour, never behind lists or the editor. Off, Rotate (a random image each launch,
// the default) or one picked image. No images found: the feature stays hidden.
import { useSyncExternalStore } from 'react';

export type ArtPref = 'off' | 'rotate' | `art-${string}`;
export interface Art {
  id: string;
  url: string;
  /** the image is mostly dark or light (the scrim over it stays the theme's own either way) */
  tone: 'dark' | 'light' | null;
  /** CSS object-position that keeps the subject in frame */
  pos: string;
}

// apps/desk/packaging/art: the brand set (also shipped to Resources/packaging/art for the start-up window)
const files = import.meta.glob<string>('../../../../packaging/art/art-*.webp', { eager: true, query: '?url', import: 'default' });
const manifests = import.meta.glob('../../../../packaging/art/manifest.json', { eager: true, import: 'default' });

type Meta = { id?: string; file?: string; tone?: string; focal?: string; objectPosition?: string; credit?: string };
const items: Meta[] = (() => {
  const m = Object.values(manifests)[0] as { items?: Meta[] } | undefined;
  return Array.isArray(m?.items) ? m.items : [];
})();
const posOf = (m: Meta) => m.objectPosition ?? (m.focal === 'left' ? '25% 50%' : m.focal === 'right' ? '75% 50%' : '50% 50%');

export const ARTS: Art[] = Object.entries(files)
  .map(([p, url]) => {
    const id = p.replace(/^.*\/(art-[^/]+)\.webp$/, '$1');
    const m = items.find((x) => x.id === id) ?? {};
    return { id, url, tone: m.tone === 'dark' || m.tone === 'light' ? m.tone : null, pos: posOf(m) } as Art;
  })
  .sort((a, b) => a.id.localeCompare(b.id));

// Rotate: one random image per launch, steady while the app is open
const launchPick = ARTS.length ? ARTS[Math.floor(Math.random() * ARTS.length)] : null;

let pref: ArtPref = 'rotate';
const subs = new Set<() => void>();

export function setArtPref(p: string | undefined) {
  const v = (p === 'off' || p === 'rotate' || (p && /^art-[\w-]+$/.test(p)) ? p : 'rotate') as ArtPref;
  if (v === pref) return;
  pref = v;
  for (const f of subs) f();
}

export function currentArt(p: ArtPref = pref): Art | null {
  if (p === 'off' || !ARTS.length) return null;
  if (p === 'rotate') return launchPick;
  return ARTS.find((a) => a.id === p) ?? launchPick;
}

function sub(f: () => void) {
  subs.add(f);
  return () => void subs.delete(f);
}

export function useArt(): Art | null {
  const p = useSyncExternalStore(sub, () => pref, () => pref);
  return currentArt(p);
}
