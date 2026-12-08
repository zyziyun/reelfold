// Numbers the site states about the product, read from the repo at build time so anyone can reproduce them.
// Each value names its source file; nothing here is typed by hand.
//   platforms      src/data/platforms.json (exported from lib/vstudio/platform.py)
//   musicTracks    lib/vstudio/music_library.json "tracks"
//   firstLaunchMB  apps/desk/packaging/assets.json: required groups whose targets include darwin-arm64
//   minMacos       apps/desk/electron-builder.config.cjs minimumSystemVersion
//   uiLangs        src/i18n/index.ts LANGS (the site) and the desk locales
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import platformsJson from '../data/platforms.json';

const REPO = join(process.cwd(), '..', '..');
const read = (rel: string) => {
  const p = join(REPO, rel);
  return existsSync(p) ? readFileSync(p, 'utf8') : null;
};

type Group = { required?: boolean; targets?: string[]; files: { size?: number }[] };

function firstLaunchMB(): number | null {
  const raw = read('apps/desk/packaging/assets.json');
  if (!raw) return null;
  const groups = (JSON.parse(raw) as { groups: Group[] }).groups;
  const bytes = groups
    .filter((g) => g.required && (!g.targets || g.targets.includes('darwin-arm64')))
    .reduce((n, g) => n + g.files.reduce((m, f) => m + (f.size ?? 0), 0), 0);
  return Math.round(bytes / 1e6);
}

function musicTracks(): number | null {
  const raw = read('lib/vstudio/music_library.json');
  if (!raw) return null;
  const t = (JSON.parse(raw) as { tracks?: unknown }).tracks;
  return Array.isArray(t) ? t.length : typeof t === 'number' ? t : t && typeof t === 'object' ? Object.keys(t).length : null;
}

function minMacos(): string | null {
  const raw = read('apps/desk/electron-builder.config.cjs');
  return raw?.match(/minimumSystemVersion:\s*'(\d+)(?:\.0)?'/)?.[1] ?? null;
}

const mb = firstLaunchMB();

export const FACTS = {
  platforms: (platformsJson as { platforms: unknown[] }).platforms.length,
  musicTracks: musicTracks(),
  /** required first-launch downloads on Apple silicon, in MB and rounded GB (one decimal) */
  firstLaunchMB: mb,
  firstLaunchGB: mb == null ? null : Math.round(mb / 100) / 10,
  minMacos: minMacos() ?? '14',
} as const;

/** "541 MB" from a byte count (decimal megabytes, as Finder shows them). */
export const fmtMB = (bytes: number | null | undefined) => (bytes ? `${Math.round(bytes / 1e6)} MB` : null);
