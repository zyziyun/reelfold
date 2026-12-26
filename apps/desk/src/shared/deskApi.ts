// The API the preload exposes as window.desk.
import type { LedgerEvent } from './ledger';
import type { ModelsMsg } from './aiModels';
import type { AiRoutes, AuthStatusMsg, KeyName, ProviderId } from './aiRoutes';
import type { AssetsStatusMsg } from './assets';
import type { ChannelMsg, ChannelPrefs } from './channels';
import type { Adapter } from './publish/adapterSchema';
import type { ApiStatusMsg, PostPackageMsg, YtResumeInfo, YtPublishReq, YtPublishResult } from './publish/apiPlatforms';
import type { EmbedBlock } from './publish/embedBlock';
import type { Confirmation } from './publish/gating';
import type { CompanionStatus } from './companion/types';
import type { EngineInfo } from './types';
import type { UpdateStateMsg } from './update';
import type { ScreensReply, TakeInfo } from './recIpc';

export interface PublishStateMsg {
  adapterId: string | null;
  account: string | null;
  url: string;
  title: string;
  loading: boolean;
  canGoBack: boolean;
  canGoForward: boolean;
  visible: boolean;
  /** a sign-in provider refused the built-in browser (the page is hidden; explain + the right action) */
  blocked?: EmbedBlock | null;
}

export interface FillStepMsg {
  field: string;
  kind: string;
  status: 'running' | 'ok' | 'not-found' | 'error';
  detail?: string;
}

export type FillResult =
  | { ok: true; results: FillStepMsg[]; job: string; platform: string }
  | { ok: false; reason: string; detail?: string };

export interface DueMsg {
  ids: string[];
  /** an official API is handling (or failed) this post */
  api: Record<string, { status: 'uploading' | 'done' | 'failed' | 'unverified'; detail?: string; tries: number } | null>;
}

export type PostFillMsg =
  | { ok: true; postId: string; adapterId: string; account: string; results: FillStepMsg[]; video: string; cover: string | null }
  | { ok: false; reason: 'no-post' | 'posted' | 'no-adapter' | 'adapter-todo' | 'no-account' | 'no-file' | 'edit-pending' | 'version-unavailable' | 'file-missing' | 'login-required' | 'page-failed' | 'debugger-busy' | 'use-api' | 'cancelled'; detail?: string; adapterId?: string; account?: string };

export interface PostedEntryMsg {
  batchId: string;
  code: string;
  job: string;
  platform: string;
  adapterId: string;
  account: string;
  url: string | null;
  at: string;
}

export interface SettingsMsg {
  enginePath?: string;
  python?: string;
  lang: 'en' | 'zh-CN' | 'fr';
  /** light (default), dark, or follow the system appearance */
  theme: 'studio-dark' | 'notebook-light' | 'system';
  accent?: 'teal' | 'red';
  /** Settings › General › Background: off, a random image each launch (default) or one image id (art-01 ...) */
  background?: string;
  accounts: Record<string, string[]>;
  resolved?: { enginePath?: string; python: string; dataDir: string; runtime?: string };
  /** a built app (engine path / Python are fixed, developer settings hidden) */
  packaged?: boolean;
  platform?: string;
  /** 'mas': the Mac App Store (Lite) build (src/shared/edition.ts) */
  edition?: 'full' | 'mas';
  firstRunDone?: boolean;
  defaultPlatforms?: string[];
  personaPath?: string;
  cleanupDays?: number;
  aiRoutes?: AiRoutes;
  channels?: Record<string, ChannelPrefs>;
  /** Settings › Advanced › Experimental: the AI-generated series formats (Create's sketch, talk show, ad, product spot) */
  experimental?: boolean;
  /** the clip editor's chat: AI edits wait for her Apply (default off: they apply at once, with Undo) */
  askAiEdits?: boolean;
  /** new projects from Home run on autopilot (default true); false = "Ask me first" (plan to confirm + a pilot) */
  autopilot?: boolean;
  /** Create page flag (DESK_CREATE=1/0 overrides it) */
  createPage?: boolean;
  /** the Studio (one list of every video, one page per video); resolved with DESK_STUDIO in main */
  studio?: boolean;
  createLocalGen?: boolean;
  /** anonymous usage counts: 'on' only after she chose it; unset (never asked) = off */
  usagePings?: 'on' | 'off';
  openAtLogin?: boolean;
  publishApi?: Partial<Record<'youtube' | 'tiktok' | 'x' | 'instagram', { auto: boolean }>>;
  /** Settings > Voice: the free Chinese voice's speaker (shared/voices.ts) */
  zhVoice?: string;
  zhEngine?: 'qwen' | 'system';
  systemZhVoice?: string;
  enEngine?: 'auto' | 'kokoro' | 'system';
  systemEnVoice?: string;
  /** Settings > Voice: the built-in (Kokoro) Chinese voice until the free one is downloaded */
  zhLocal?: boolean;
}

export interface UsageStatusMsg {
  on: boolean;
  /** this build may send (installed app; development builds and tests never send) */
  allowed: boolean;
  installId: string | null;
  queued: number;
  lastSentDay: string | null;
  docs: string;
}
export type UsageNumbersMsg = Partial<Record<'clips' | 'formats' | 'minutes_in' | 'count' | 'platform_count', number>>;

export type SecretName = KeyName;

export interface AiRoutesMsg {
  /** the creator's own choices (null: none yet, the persona's routes apply) */
  saved: AiRoutes | null;
  /** the persona / client routes the engine reports (the starting values) */
  initial: AiRoutes;
  /** what runs: saved ?? initial */
  routes: AiRoutes;
}

export interface AiTestMsg {
  ok: boolean;
  provider: string;
  model?: string | null;
  error?: string;
  seconds?: number;
}

export interface TermStartMsg {
  id: string;
  display: string;
  backend: 'pty' | 'python' | 'script' | 'pipe';
}

export interface SecretsStatusMsg {
  /** 'keychain': OS keychain-backed encryption (macOS Keychain / Windows DPAPI / libsecret) */
  backend: 'keychain' | 'basic' | 'unavailable';
  keys: Record<SecretName, boolean>;
}

export interface FillRequestMsg {
  batchId: string;
  code: string;
  job: string;
  platform: string;
  adapterId: string;
  account: string;
  /** adapter params (Reddit: subreddit) - fill only */
  params?: Record<string, string>;
}

export type { UpdateStateMsg };

export interface DeskApi {
  engineInfo(): Promise<EngineInfo>;
  restartEngine(): Promise<EngineInfo>;
  /** 'board': a board file OR a project folder (HyperFrames) - Create's Import board */
  openFile(kind: 'video' | 'segments' | 'persona' | 'python' | 'board' | 'image'): Promise<string | null>;
  openFolder(): Promise<string | null>;
  /** the export card's "Save to" folder (opens at ``defaultPath``, the last one) */
  exportFolder(defaultPath?: string): Promise<string | null>;
  /** copy an exported render into ``dir`` as ``name`` (+ its extension; a free name) -> the new file */
  saveExport(file: string, dir: string, name: string, withAudio?: boolean): Promise<string>;
  openExternal(url: string): Promise<void>;
  /** feedback + problem reports (never sends by itself) */
  support: import('./supportIpc').SupportApi;
  showItem(path: string): Promise<void>;
  /** how many files a folder holds (top level, hidden ones left out); null when it cannot be read */
  countFiles(path: string): Promise<number | null>;
  /** open <userData>/logs in Finder / Explorer */
  openLogs(): Promise<void>;
  copyText(text: string): Promise<void>;
  getSettings(): Promise<SettingsMsg>;
  setSettings(patch: Partial<Pick<SettingsMsg, 'enginePath' | 'python' | 'lang' | 'theme' | 'accent' | 'background' | 'defaultPlatforms' | 'cleanupDays' | 'experimental' | 'askAiEdits' | 'autopilot' | 'createPage' | 'createLocalGen' | 'studio' | 'usagePings' | 'openAtLogin' | 'zhVoice' | 'zhLocal' | 'zhEngine' | 'systemZhVoice' | 'enEngine' | 'systemEnVoice'>>): Promise<SettingsMsg>;
  openFiles(kind: 'video' | 'any' | 'review'): Promise<string[]>;
  /** absolute path of a file dropped on the window (Electron webUtils; '' when unavailable) */
  pathForFile(file: File): string;
  /** system notification (only when the window is in the background); clicking it focuses the app at `route` */
  notify(title: string, body: string, route?: string): Promise<void>;
  /** the Dock badge (macOS; the taskbar elsewhere): how many videos need her, 0 clears it */
  setBadge(n: number): Promise<void>;
  saveText(defaultName: string, text: string): Promise<string | null>;
  firstRun: {
    complete(defaultPlatforms: string[], skipped?: boolean): Promise<SettingsMsg>;
  };
  /** opt-in anonymous usage counts (Settings › General › Privacy); every call is a no-op while sharing is off */
  usage: {
    status(): Promise<UsageStatusMsg>;
    track(ev: 'batch_done' | 'export_done' | 'publish_package', n?: UsageNumbersMsg): Promise<void>;
    resetId(): Promise<UsageStatusMsg>;
    deleteData(): Promise<{ ok: boolean; deleted?: number; error?: string; status: UsageStatusMsg }>;
  };
  /** the local value ledger ("Your numbers"): kept in <userData>/ledger.jsonl, never sent anywhere */
  ledger: {
    add(e: LedgerEvent): Promise<boolean>;
    read(): Promise<LedgerEvent[]>;
  };
  secrets: {
    status(): Promise<SecretsStatusMsg>;
    set(name: SecretName, value: string): Promise<SecretsStatusMsg>;
    clear(name: SecretName): Promise<SecretsStatusMsg>;
  };
  persona: {
    import(path: string): Promise<SettingsMsg>;
    clear(): Promise<SettingsMsg>;
  };
  publish: {
    adapters(): Promise<{ adapters: Adapter[]; errors: { file: string; error: string }[] }>;
    accounts(): Promise<Record<string, string[]>>;
    channels(): Promise<ChannelMsg[]>;
    updateChannel(adapterId: string, account: string, patch: { name?: string; times?: string[] }): Promise<ChannelMsg[]>;
    removeAccount(adapterId: string, account: string, signOut: boolean): Promise<ChannelMsg[]>;
    addAccount(adapterId: string, account: string): Promise<Record<string, string[]>>;
    open(adapterId: string, account: string, page: 'upload' | 'login'): Promise<void>;
    setBounds(b: { x: number; y: number; width: number; height: number }): Promise<void>;
    hide(): Promise<void>;
    navigate(action: 'back' | 'forward' | 'reload' | 'upload' | 'login'): Promise<void>;
    confirmPackage(batchId: string, code: string): Promise<Confirmation>;
    confirmations(batchId: string): Promise<Confirmation[]>;
    fill(req: FillRequestMsg): Promise<FillResult>;
    markPosted(req: FillRequestMsg & { url?: string }): Promise<PostedEntryMsg>;
    caption(batchId: string, job: string, platform: string): Promise<{ title: string; description: string; tags: string[]; video: string }>;
    postedLog(batchId?: string): Promise<PostedEntryMsg[]>;
    /** posts whose time has come and that she still has to publish (ticks the scheduler first) */
    due(): Promise<DueMsg>;
    /** open the upload page of a scheduled post in its account's session and fill it (never presses Publish) */
    fillPost(postId: string, account?: string): Promise<PostFillMsg>;
    controlFill(postId: string, action: 'pause' | 'resume' | 'cancel'): Promise<boolean>;
    /** redacted snapshot of the page open in the built-in browser -> a local file (selector tuning) */
    capture(): Promise<{ file: string; nodes: number }>;
    /** a post's file made for its platform, cover and copy */
    postPackage(postId: string): Promise<PostPackageMsg>;
    api: {
      status(): Promise<ApiStatusMsg[]>;
      /** her own Google Cloud OAuth client (Desktop app); the secret Google shows with it, when there is one */
      setClient(clientId: string, clientSecret?: string): Promise<ApiStatusMsg[]>;
      /** sign in with Reelfold's OAuth client */
      useBuiltin(): Promise<ApiStatusMsg[]>;
      /** OAuth in the system browser for one publishing account; resolves when Google answered */
      connect(account: string, playlists?: boolean, captions?: boolean): Promise<ApiStatusMsg[]>;
      cancel(): Promise<void>;
      /** an account (or, with forgetClient, her own client and every account) */
      disconnect(account?: string, forgetClient?: boolean): Promise<ApiStatusMsg[]>;
      setAuto(auto: boolean): Promise<ApiStatusMsg[]>;
      playlists(account: string): Promise<{ id: string; title: string }[]>;
      pendingUpload(postId: string): Promise<YtResumeInfo | null>;
      resume(postId: string, account: string): Promise<YtPublishResult>;
      refresh(postId: string): Promise<YtPublishResult>;
      /** her Publish / Schedule click: upload through the YouTube Data API (progress: 'publish:ytProgress') */
      publish(req: YtPublishReq): Promise<YtPublishResult>;
    };
  };
  assets: {
    status(): Promise<AssetsStatusMsg & { bundled: boolean }>;
    /** queue groups for background download; returns at once */
    install(ids?: string[]): Promise<AssetsStatusMsg>;
    /** cancel the running download + the queue, or one queued / running group */
    cancel(id?: string): Promise<void>;
  };
  update: {
    /** the current state, without checking */
    get(): Promise<UpdateStateMsg>;
    /** check now (Settings › General › Check for updates) */
    check(): Promise<UpdateStateMsg>;
    /** quit, install the downloaded update and relaunch; -> the state (error, in plain words, when it cannot) */
    install(): Promise<UpdateStateMsg>;
  };
  on(event: 'publish:state' | 'publish:fillStep' | 'engine:status' | 'assets:progress' | 'update:state' | 'history:changed' | 'notify:open' | 'term:data' | 'term:exit' | 'ai:routes' | 'publish:due' | 'publish:posted' | 'publish:channels' | 'publish:ytProgress' | 'support:problem' | 'support:open' | 'import:open' | 'phone:status', cb: (data: unknown) => void): () => void;
  /** Settings › Phone: use Reelfold from your phone (main/companion) */
  phone: {
    status(): Promise<CompanionStatus>;
    set(on: boolean, relayUrl?: string): Promise<CompanionStatus>;
    pair(): Promise<CompanionStatus>;
    cancelPair(): Promise<CompanionStatus>;
    remove(id: string): Promise<CompanionStatus>;
  };
  /** watch these folders for live job changes ('history:changed' events); -> the folders watched */
  watchHistory(roots: string[]): Promise<string[]>;
  /** Lite (Mac App Store) build: ask once to keep reading dropped files after a relaunch (no-op elsewhere) */
  grantAccess?(paths: string[]): Promise<{ needed: boolean; granted: boolean }>;
  /** source cleanup: a dialog lists the exact files; only on confirm are they moved to the Trash */
  ai: {
    status(opts?: { refresh?: boolean; probe?: boolean; providers?: string[] }): Promise<AuthStatusMsg>;
    test(provider: string): Promise<AiTestMsg>;
    /** run the CLI's login / logout command (from the engine) in the in-app terminal */
    terminal(req: { provider: ProviderId; action: 'login' | 'logout'; variant?: 'console' | 'sso' | 'device'; cols: number; rows: number }): Promise<TermStartMsg>;
    input(id: string, data: string): Promise<void>;
    resize(id: string, cols: number, rows: number): Promise<void>;
    kill(id: string): Promise<void>;
    routes(): Promise<AiRoutesMsg>;
    setRoutes(routes: AiRoutes | null): Promise<AiRoutesMsg>;
    /** the models each provider can use here (cached in main unless refresh) */
    models(opts?: { refresh?: boolean; providers?: string[] }): Promise<ModelsMsg>;
  };
  /** Create recorder (main refuses while the Create flag is off) */
  rec: {
    browserCapture(lang: 'en' | 'zh' | 'fr', sourceUrl?: string): Promise<void>;
    status(): Promise<{ camera: string; microphone: string; screen: string; platform: string; release: string }>;
    ask(kind: 'camera' | 'microphone'): Promise<boolean>;
    openPrivacy(pane: 'camera' | 'microphone' | 'screen'): Promise<void>;
    begin(req: { slug: string; title?: string; script: string[]; tracks: ('camera' | 'mic' | 'screen')[]; series?: string; episode?: string; shot?: string; mime?: Partial<Record<'camera' | 'mic' | 'screen', string>>; studio?: boolean; group?: string; pickup?: boolean }): Promise<{ sessionId: string; dir: string }>;
    chunk(req: { sessionId: string; track: 'camera' | 'mic' | 'screen'; seq: number; data: Uint8Array; startMs?: number }): Promise<{ ok: boolean; seq: number }>;
    mark(req: { sessionId: string; t: number; kind: 'line' | 'retake'; line: number }): Promise<{ ok: boolean; n: number }>;
    end(sessionId: string, secs?: number): Promise<{ dir: string; tracks: string[]; marks: number }>;
    /** the finished takes of one Record visit, newest first */
    list(group: string): Promise<TakeInfo[]>;
    recover(): Promise<{ id: string; dir: string }[]>;
    /** delete a finished take: its folder goes to the Trash */
    discard(sessionId: string): Promise<{ ok: boolean }>;
    /** what she can share; access 'denied' = macOS Screen Recording is off for Reelfold (asks once) */
    screens(): Promise<ScreensReply>;
    /** the source the next getDisplayMedia shares */
    screenPick(id: string, appAudio?: boolean): Promise<{ ok: boolean }>;
  };
  confirmCleanup(batchId: string): Promise<{ confirmed: boolean; trashed: string[]; failed: string[]; outside: string[] }>;
  /** Delete › Move to Trash, step 2: the engine's pending delete ``id`` goes to the Trash (main/trash.ts) */
  trashPending(id: string): Promise<{ trashed: string[]; failed: string[]; back: { key: string; name: string }[] }>;
  /** pending deletes the app left when it quit before their Undo toast was gone: moved to the Trash now */
  trashStale(): Promise<{ n: number }>;
  mediaUrl(path: string): string;
}
