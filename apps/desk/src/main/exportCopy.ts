// The export card's "Save to" (dogfood 2026-12-08: Export wrote into the project's renders folder only, no save
// location): a finished render is copied into the folder she picked, named after the clip and the platform. Only a
// video / cover / caption file is copied, never over an existing file ("name (2).mp4").
import fs from 'node:fs';
import path from 'node:path';

const KINDS = new Set(['.mp4', '.mov', '.m4v', '.mkv', '.webm', '.jpg', '.jpeg', '.png', '.srt', '.vtt']);

/** "Golden hour: TikTok 9:16" -> a file name every OS takes ("Golden hour - TikTok 9x16"), at most 120 chars */
export function exportName(name: string): string {
  const s = name
    .replace(/(\d+):(\d+)/g, '$1x$2')
    .replace(/[\\/:*?"<>|]+/g, ' - ')
    .replace(/\p{Cc}+/gu, ' ')
    .replace(/\s+/g, ' ')
    .replace(/^[\s.-]+|[\s.-]+$/g, '')
    .slice(0, 120)
    .trim();
  return s || 'Reelfold export';
}

export async function saveExportCopy(file: string, dir: string, name: string): Promise<string> {
  const ext = path.extname(file).toLowerCase();
  if (!KINDS.has(ext)) throw new Error('not an exported video');
  const st = await fs.promises.stat(file);
  if (!st.isFile()) throw new Error('not an exported video');
  const d = await fs.promises.stat(dir).catch(() => null);
  if (!d?.isDirectory()) throw new Error('the folder is gone');
  const base = exportName(name);
  for (let n = 1; n < 1000; n++) {
    const dst = path.join(dir, `${base}${n > 1 ? ` (${n})` : ''}${ext}`);
    try {
      await fs.promises.copyFile(file, dst, fs.constants.COPYFILE_EXCL);
      return dst;
    } catch (e) {
      if ((e as NodeJS.ErrnoException).code !== 'EEXIST') throw e;
    }
  }
  throw new Error('no free file name');
}
