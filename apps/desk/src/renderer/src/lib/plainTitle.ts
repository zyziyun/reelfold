// Plain titles for what the engine names for itself. A project planned without a name is "vlog-1" or
// "talkinghead-1", its first piece "main" or "primary.final": fine on disk, meaningless to a creator. The lists, the
// run page and Home show the kind of video instead ("Vlog", "Talking head"), and a piece of it "Video 2". A name she
// gave (or the AI did) is never touched.
import { t, tk } from '../i18n';

const BARE = new Set(['main', 'primary', 'final', 'clip', 'video', 'output', 'master']);

/** True for an id the engine made up: `vlog-1`, `talkinghead-12`, `main`, `primary.final`, `clip_3`. */
export function isEngineName(s: string | null | undefined): boolean {
  const x = (s ?? '').trim();
  if (!x) return true;
  if (BARE.has(x)) return true;
  if (/^\d{1,4}$/.test(x)) return true; // a numbered piece: 001
  if (/^[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*[-_]\d{1,3}$/.test(x)) return true; // recipe-N, clip_3
  return /^[a-z0-9_-]+(?:\.[a-z0-9_-]+)+$/.test(x) && !/\.(?:mp4|mov|m4v|webm|mkv)$/.test(x); // primary.final
}

/** The kind of video in words ("Talking head"), else "Video". */
export function kindWords(type: string | null | undefined): string {
  const key = `type.${type ?? 'other'}`;
  const w = tk(key);
  return w === key || !type || type === 'other' ? t('plain.video') : w;
}

/** A project's title as she reads it. */
export function plainProject(i: { name?: string | null; type?: string | null }): string {
  return isEngineName(i.name) ? kindWords(i.type) : (i.name as string);
}

/** A piece's (clip's) title: its own when it has one, else its project's, numbered when the project has several.
 * `id`: the clip's job id - a title that is just that id ("talk", "lesson_part1": the engine's fallback when no title
 * was written) is not a title either. */
export function plainClip(title: string | null | undefined, project: { name?: string | null; type?: string | null }, pos?: [number, number] | null, id?: string | null): string {
  if (!isEngineName(title) && !(id && title?.trim() === id)) return title as string;
  const p = plainProject(project);
  return pos && pos[1] > 1 ? t('plain.videoN', { title: p, n: pos[0] }) : p;
}

/** A job id in the engine's log ("main", "vlog-1") as a word for the run page's story. */
export function plainJob(job: string, project: { name?: string | null; type?: string | null }): string {
  return isEngineName(job) ? plainProject(project) : job;
}
