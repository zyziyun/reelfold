// The export card's platforms and what each export writes (dogfood 2026-12-08: a clip made for YouTube Shorts +
// TikTok opened the card with Douyin ticked; exporting its existing 9:16 version asked to "Make a 9:16 version" and
// its second answer removed the 9:16 exports; Show in Finder then revealed the pre-edit file). Pure: the card, the
// clip page and the unit tests share it.
import type { ClipFile, OutputDoc } from '../../../shared/v04';
import { EXPORT_PLATFORMS } from '../../../shared/chatEdit';
import { targetAspect } from './versions';

type Doc = Pick<OutputDoc, 'files' | 'exports'> & Partial<Pick<OutputDoc, 'targets' | 'undo' | 'renders'>>;

const TARGETS = new Set<string>(EXPORT_PLATFORMS.map((p) => p.target));

/** a platform as the clip names it ("youtube-shorts", "tiktok:vertical", "youtube:vertical") -> its export target */
export function exportTarget(pf: string | null | undefined): string | null {
  if (!pf) return null;
  if (TARGETS.has(pf)) return pf;
  const [name, ori] = pf.split(':');
  if (name === 'youtube' && ori === 'vertical') return 'youtube-shorts:vertical';
  return EXPORT_PLATFORMS.find((p) => p.id === name)?.target ?? null;
}

/** the export target of the clip's own (first) file: its platform, else its shape (international first) */
export function primaryTarget(doc: Doc): string {
  const f = doc.files[0];
  const own = exportTarget(f?.platform) ?? (f?.platforms ?? []).map(exportTarget).find((x): x is string => !!x);
  if (own && (!f?.aspect || targetAspect(own) === f.aspect)) return own;
  const a = f?.aspect;
  const planned = (doc.targets ?? []).map(exportTarget).find((x): x is string => !!x && targetAspect(x) === a);
  if (planned) return planned;
  return a === '9:16' ? 'tiktok:vertical' : a === '3:4' ? 'xiaohongshu:vertical' : 'youtube:horizontal';
}

/** what the card ticks: the platforms she posts the clip to (``prefer``: the version she exports from, else the
 * clip's own platforms), in the card's order (international first); the clip's own shape when none is known */
export function defaultExportTargets(doc: Doc, prefer?: string[] | null): string[] {
  const from = prefer?.length ? prefer : doc.targets ?? [];
  const want = new Set(from.map(exportTarget).filter((x): x is string => !!x));
  const out = EXPORT_PLATFORMS.map((p) => p.target).filter((x) => want.has(x));
  return out.length ? out : [primaryTarget(doc)];
}

/** the clip already has this shape: a file of it, or an export of it */
export function hasShape(doc: Doc, aspect: string | null | undefined): boolean {
  if (!aspect) return true;
  return doc.files.some((f) => f.aspect === aspect) || doc.exports.some((x) => targetAspect(x.target) === aspect);
}

/** an export target's file that is current as it is: the clip was never edited and one of its files is made for
 * that platform (or has its shape) - exporting it renders nothing, the file itself is the export */
export function currentOriginal(doc: Doc, target: string): ClipFile | null {
  if ((doc.undo ?? 0) > 0 || (doc.renders ?? []).some((r) => r.fresh)) return null;
  const mine = (f: ClipFile) => [f.platform, ...(f.platforms ?? [])].some((p) => !!p && exportTarget(p) === target);
  const a = targetAspect(target);
  return doc.files.find(mine) ?? doc.files.find((f) => f.aspect === a) ?? null;
}
