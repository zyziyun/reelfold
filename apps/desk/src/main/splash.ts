// The start-up window (brand splash S1) shown while the engine boots: the Reelfold lockup, the tagline in her UI
// language, the real version and the boot step the main process is on. It closes as soon as the main window is
// ready to show. The page is packaging/splash/splash.html (static, no script): this module fills it in.
import { BrowserWindow } from 'electron';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

export type SplashLang = 'en' | 'zh-CN' | 'fr';
/** The boot steps index.ts reports: assets scan, engine process start, first page load (or the engine failed, or
 * refused to start because its API version is not this app's: 'mismatch', desk_engine/handshake.py). */
export type BootStep = 'scan' | 'engine' | 'ui' | 'failed' | 'mismatch';

export const SPLASH_SIZE = { width: 640, height: 400 } as const;

/** How far the bar is at each step. It moves only when a real step is reached; it never creeps on its own. */
export const BOOT_PROGRESS: Record<BootStep, number> = { scan: 0.15, engine: 0.45, ui: 0.85, failed: 0.85, mismatch: 0.85 };

interface SplashCopy {
  tagline: string;
  meta: string;
  steps: Record<BootStep, string>;
}

const COPY: Record<SplashLang, SplashCopy> = {
  en: {
    tagline: 'Your footage, ready for every platform.',
    meta: 'open source, MIT',
    steps: { scan: 'Checking local models', engine: 'Starting the editing engine', ui: 'Opening your workspace', failed: 'The engine did not start. Opening anyway', mismatch: 'The engine is from another version of the app. Opening anyway' },
  },
  'zh-CN': {
    tagline: '一条素材，剪好发遍每个平台。',
    meta: '开源 · MIT',
    steps: { scan: '正在检查本地模型', engine: '正在启动剪辑引擎', ui: '正在打开工作台', failed: '引擎没有启动，先打开窗口', mismatch: '引擎与当前应用版本不一致，先打开窗口' },
  },
  fr: {
    tagline: 'Vos rushes, prêts pour chaque plateforme.',
    meta: 'open source, MIT',
    steps: { scan: 'Vérification des modèles locaux', engine: 'Démarrage du moteur de montage', ui: 'Ouverture de l’espace de travail', failed: 'Le moteur n’a pas démarré. Ouverture quand même', mismatch: 'Le moteur vient d’une autre version de l’app. Ouverture quand même' },
  },
};

export function splashCopy(lang: SplashLang): SplashCopy {
  return COPY[lang] ?? COPY.en;
}

/** The step to show once the engine start settled: ready, refused (another engine API) or failed. */
export function settledStep(err?: unknown): BootStep {
  if (err === undefined) return 'ui';
  return (err as { code?: unknown } | null)?.code === 'engine-mismatch' ? 'mismatch' : 'failed';
}

/** The saved UI language; before the first save, the system's first preferred language (zh / fr / else en). */
export function splashLang(saved: string | undefined, system: readonly string[]): SplashLang {
  const pick = (l: string | undefined): SplashLang | null =>
    !l ? null : /^zh/i.test(l) ? 'zh-CN' : /^fr/i.test(l) ? 'fr' : /^en/i.test(l) ? 'en' : null;
  return pick(saved) ?? pick(system[0]) ?? 'en';
}

/** One background from packaging/art/manifest.json (shared with the in-app backgrounds). */
export interface ArtItem {
  id: string;
  file: string;
  tone: 'dark' | 'light';
  focal: 'left' | 'right' | 'center';
  splash: boolean;
  objectPosition?: string;
}

export interface SplashArt {
  url: string;
  position: string;
}

/** The first launch always shows art-01 (the glass fan of the brand splash); later launches pick at random among the
 * images that pass the splash's text-contrast check (`splash: true`). */
export function pickArt(items: readonly ArtItem[], firstLaunch: boolean, rand: () => number = Math.random): ArtItem | null {
  const ok = items.filter((i) => i.splash);
  if (!ok.length) return null;
  if (firstLaunch) return ok.find((i) => i.id === 'art-01') ?? ok[0];
  return ok[Math.min(ok.length - 1, Math.floor(rand() * ok.length))];
}

/** Reads the manifest in `dir` and picks one; null when the folder or manifest is missing (the page stays plain). */
export function splashArt(dir: string, firstLaunch: boolean, rand?: () => number): SplashArt | null {
  try {
    const items = (JSON.parse(fs.readFileSync(path.join(dir, 'manifest.json'), 'utf8')) as { items: ArtItem[] }).items;
    const a = pickArt(items, firstLaunch, rand);
    if (!a || path.basename(a.file) !== a.file) return null;
    return { url: pathToFileURL(path.join(dir, a.file)).href, position: a.objectPosition ?? '70% 50%' };
  } catch {
    return null;
  }
}

/** The script run in the splash page: sets the art (waits until it is decoded) and the copy for a step. Values are
 * JSON-encoded, never spliced as code. */
export function splashScript(lang: SplashLang, version: string, step: BootStep, done = false, art: SplashArt | null = null): string {
  const c = splashCopy(lang);
  const s = {
    lang: lang === 'zh-CN' ? 'zh-CN' : lang,
    tagline: c.tagline,
    meta: `v${version} · ${c.meta}`,
    step: c.steps[step],
    p: done ? 1 : BOOT_PROGRESS[step],
    art,
  };
  return `(async () => { const s = ${JSON.stringify(s)}; const $ = (id) => document.getElementById(id);
document.documentElement.lang = s.lang; $('tag').textContent = s.tagline; $('meta').textContent = s.meta;
$('step').textContent = s.step; $('bar').style.transform = 'scaleX(' + s.p + ')'; document.body.dataset.step = ${JSON.stringify(step)};
const img = $('art'); if (s.art && img.dataset.src !== s.art.url) { img.dataset.src = s.art.url; img.style.objectPosition = s.art.position;
img.src = s.art.url; await img.decode().catch(() => {}); } })()`;
}

export interface SplashOptions {
  /** folder holding splash.html and wordmark-latin.svg */
  dir: string;
  lang: SplashLang;
  version: string;
  /** false: created but never shown (hidden test windows) */
  show: boolean;
  /** background picked for this launch (splashArt) */
  art: SplashArt | null;
  log: (msg: string) => void;
}

export class Splash {
  private win: BrowserWindow | null;
  private current: BootStep = 'scan';
  private loaded = false;
  private closing = false;

  constructor(private o: SplashOptions) {
    const w = new BrowserWindow({
      ...SPLASH_SIZE,
      frame: false,
      resizable: false,
      maximizable: false,
      minimizable: false,
      fullscreenable: false,
      skipTaskbar: true,
      center: true,
      show: false,
      backgroundColor: '#0c0a09', // Tailwind stone-950, the art's own black
      title: 'Reelfold',
      webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, webviewTag: false, spellcheck: false },
    });
    this.win = w;
    const wc = w.webContents;
    wc.setWindowOpenHandler(() => ({ action: 'deny' }));
    wc.on('will-navigate', (e) => e.preventDefault());
    wc.once('did-finish-load', () => {
      this.loaded = true;
      void this.paint().then(() => {
        if (this.o.show && !this.closing && !w.isDestroyed()) w.show();
      });
    });
    w.on('closed', () => (this.win = null));
    void w.loadFile(path.join(o.dir, 'splash.html')).catch((e: unknown) => this.o.log(`[splash] load failed: ${String((e as Error)?.message ?? e)}`));
    // never outlive a start-up that went wrong somewhere else
    setTimeout(() => this.close(), 90_000).unref?.();
  }

  get window(): BrowserWindow | null {
    return this.win;
  }

  step(s: BootStep) {
    if (this.closing) return;
    this.current = s;
    this.o.log(`[splash] ${s}`);
    void this.paint();
  }

  /** The main window is ready: fill the bar, then close. */
  done() {
    if (this.closing || !this.win) return;
    this.o.log('[splash] done');
    void this.paint(true).finally(() => setTimeout(() => this.close(), 180));
    this.closing = true;
  }

  close() {
    this.closing = true;
    if (this.win && !this.win.isDestroyed()) this.win.destroy();
    this.win = null;
  }

  private async paint(done = false) {
    const w = this.win;
    if (!w || w.isDestroyed() || !this.loaded) return;
    try {
      await w.webContents.executeJavaScript(splashScript(this.o.lang, this.o.version, this.current, done, this.o.art));
    } catch {
      /* the window went away */
    }
  }
}
