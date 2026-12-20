// Phone companion: the files a phone may see - a clip's cover and a small preview of its video - and only those the
// engine lists for that clip (GET /api/outputs/<item>). Previews are made once with the app's own ffmpeg (540p,
// about 1.2 Mbps, at most 3 minutes) into <userData>/companion-previews and read from there afterwards.
import { spawn } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

export const COVER_MAX = 3 * 1024 * 1024;
export const PREVIEW_MAX = 40 * 1024 * 1024;
export const PREVIEW_SECONDS = 180;
const IMAGE: Record<string, string> = { '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp' };
const VIDEO = new Set(['.mp4', '.mov', '.m4v', '.webm']);

interface ClipRow {
  edited_stale?: boolean;
  id: string;
  cover?: string | null;
  files?: { v?: string | number | null; path: string; aspect?: string; duration?: number | null }[];
}

export interface FileDeps {
  engine: (method: 'GET', path: string) => Promise<{ status: number; body: unknown }>;
  cacheDir: string;
  ffmpeg: () => string;
  /** H.264 encoders to try, best first (the bundled runtime's own choice, then the platform's) */
  encoders: () => string[];
  log?: (s: string) => void;
}

/** The ffmpeg arguments for one preview (pure, unit-tested): the short side becomes 540 px, never upscaled. */
export function previewArgs(src: string, out: string, encoder: string): string[] {
  const vf = "scale='if(gt(iw,ih),-2,min(540,iw))':'if(gt(iw,ih),min(540,ih),-2)',format=yuv420p";
  return ['-hide_banner', '-loglevel', 'error', '-y', '-i', src, '-t', String(PREVIEW_SECONDS), '-vf', vf, '-c:v', encoder, '-b:v', '1200k', '-maxrate', '1500k', '-bufsize', '3000k', '-c:a', 'aac', '-b:a', '96k', '-ac', '2', '-movflags', '+faststart', out];
}

function run(bin: string, args: string[]): Promise<void> {
  return new Promise((resolve, reject) => {
    const p = spawn(bin, args, { stdio: ['ignore', 'ignore', 'pipe'], windowsHide: true });
    let err = '';
    p.stderr.on('data', (b) => (err = (err + String(b)).slice(-2000)));
    p.on('error', reject);
    p.on('close', (code) => (code === 0 ? resolve() : reject(new Error(`ffmpeg exit ${code}: ${err.trim()}`))));
  });
}

export class CompanionFiles {
  private making = new Map<string, Promise<string>>();

  constructor(private readonly d: FileDeps) {}

  private async clip(item: string, clip: string): Promise<ClipRow | null> {
    const r = await this.d.engine('GET', `/api/outputs/${item}`);
    if (r.status !== 200) return null;
    const clips = (r.body as { clips?: ClipRow[] } | null)?.clips ?? [];
    return clips.find((c) => c.id === clip) ?? null;
  }

  async get(item: string, clip: string, kind: 'cover' | 'preview', variant?: string): Promise<{ data: Uint8Array; mime: string } | null> {
    const c = await this.clip(item, clip);
    if (!c || c.edited_stale) return null;
    if (kind === 'cover') {
      const p = c.cover;
      if (!p || !(path.extname(p).toLowerCase() in IMAGE)) return null;
      const st = await fs.promises.stat(p).catch(() => null);
      if (!st?.isFile() || st.size > COVER_MAX) return null;
      return { data: await fs.promises.readFile(p), mime: IMAGE[path.extname(p).toLowerCase()] };
    }
    // A phone can only select a currently listed output. Never open a supplied path.
    const src = c.files?.find(f => VIDEO.has(path.extname(f.path).toLowerCase()) &&
      (variant === undefined || JSON.stringify([f.path, f.v]) === variant))?.path;
    if (!src) return null;
    const out = await this.preview(src);
    const st = await fs.promises.stat(out);
    if (st.size > PREVIEW_MAX) return null;
    return { data: await fs.promises.readFile(out), mime: 'video/mp4' };
  }

  /** the cached preview for this exact file version, made when missing */
  async preview(src: string): Promise<string> {
    const st = await fs.promises.stat(src);
    const id = crypto.createHash('sha256').update(`${path.resolve(src)}|${st.size}|${st.mtimeMs}`).digest('hex').slice(0, 24);
    const out = path.join(this.d.cacheDir, `${id}.mp4`);
    if (fs.existsSync(out)) return out;
    const busy = this.making.get(out);
    if (busy) return busy;
    const job = (async () => {
      await fs.promises.mkdir(this.d.cacheDir, { recursive: true });
      const tmp = `${out}.${process.pid}.tmp.mp4`;
      let last: Error | null = null;
      for (const enc of [...new Set(this.d.encoders().filter(Boolean))]) {
        try {
          await run(this.d.ffmpeg(), previewArgs(src, tmp, enc));
          await fs.promises.rename(tmp, out);
          this.prune();
          return out;
        } catch (e) {
          last = e as Error;
          this.d.log?.(`[companion] preview with ${enc}: ${last.message}`);
        }
      }
      await fs.promises.rm(tmp, { force: true });
      throw last ?? new Error('no H.264 encoder');
    })().finally(() => this.making.delete(out));
    this.making.set(out, job);
    return job;
  }

  /** keep the newest 40 previews */
  private prune() {
    try {
      const files = fs
        .readdirSync(this.d.cacheDir)
        .filter((f) => f.endsWith('.mp4') && !f.includes('.tmp.'))
        .map((f) => ({ f, t: fs.statSync(path.join(this.d.cacheDir, f)).mtimeMs }))
        .sort((a, b) => b.t - a.t);
      for (const x of files.slice(40)) fs.rmSync(path.join(this.d.cacheDir, x.f), { force: true });
    } catch {
      /* best effort */
    }
  }
}
