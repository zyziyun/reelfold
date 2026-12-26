import { ReferenceButton } from './ReferenceStudy';
import { FirstCut } from './FirstCut';
// Home (ux/home-redesign A1-A6, ux/autopilot A1): say what to make, then what needs doing next, in that order.
//   start from - four starts under the composer (talking head, long recording to clips, vlog, promo / product) that
//               fill in the request, then her series in progress ("Keep creating"); the AI-generated series formats
//               join the row only with Settings › Advanced › Experimental (v4/HomeCreate). Thinner kinds (a lesson
//               into knowledge points, an interview into Q&A, a sketch) are chosen by the planner from the sentence.
//   composer  - the whole card is a drop target; files become chips; the platform chip is editable; ⌘↵ sends it:
//               the request becomes a project in All projects at once (planned and run there, on autopilot unless
//               Settings says "Ask me first") and the box is free for the next one (where AI runs lives in Settings)
//   ideas     - from her own work: the next episode of a series, a project with clips left, a recent request
//   Inbox     - the top 3 with their own button each, "n more" in one line (same count as the sidebar badge)
//   Running   - only while something runs
//   Going out today - a thin strip of today's posts
//   quiet     - "All clear" + Continue tiles; first run - the sample
// Every project / clip / post on the page is the same link as everywhere else (lib/nav).
import { ArtBand } from '../components/ArtBand';
import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, CalendarDays, Check, ChevronDown, Scissors, Clapperboard, File as FileIcon, FileText, Film, Folder, FolderOpen, Image as ImageIcon, Music, Paperclip, Play, Plus, Sparkles, Video, X } from 'lucide-react';
import type { HistoryItem } from '../../../shared/v02';
import type { CalendarPost } from '../../../shared/v04';
import { fmtAgo, fmtClock, fmtTime, getLang, t, tk, type MessageKey } from '../i18n';
import { platformName } from '../lib/platformName';
import { useEngine, useLoad } from '../lib/engine';
import type { EngineClient } from '../../../shared/engineClient';
import { DueBanner } from '../publish/DueBanner';
import { useHistory } from '../lib/history';
import { useInbox } from '../lib/inbox';
import { projectHref, selHref } from '../lib/nav';
import { go, href } from '../lib/router';
import { HomeTools } from './HomeTools';
import { composerKey as DRAFT, readDraft, reviewable } from './reviewDraft';
import { itemStatus } from '../lib/status';
import { Empty, Mosaic, StatusPill, Thumb } from './kit';
import { HomeChips, HomeGoingOut, HomeInbox, HomeRunning, HomeSkeleton, homeSignals, runCards, useChipAction, useMyPlatforms } from './HomeTriage';
import { useStudioEnabled } from '../lib/studioFlag';
import { rowHref, useStudioData } from '../lib/studioData';
import { plainClip, plainProject } from '../lib/plainTitle';
import { PlatformIcon } from './PlatformIcon';
import { PlatformPicker } from './PlatformPicker';
import { DownloadStrip, useAssets } from '../components/assets';
import { downloadSummary } from '../lib/firstRun';
import { useUi } from './ui';
import { openImport, pickImport, useImportHint } from './imports/Import';
import { WEEK_WORDS } from '../../../shared/weekPlan';
import { useWeekPlan } from '../weekplan/useWeekPlan';
import { WeekPlanCard } from '../weekplan/WeekPlanCard';
import '../theme/uxcore.css';
import './homeDash.css';
import { homePlatforms, orderPlatforms } from '../../../shared/platforms';
import { errText } from './msg';
import { IS_LITE } from '../../../shared/edition';
import { LiveCardLine } from './LiveLine';
import { liveStep, liveText } from '../lib/liveStatus';
import { itemPipeline } from '../lib/pipeline';
import { keyHint } from '../lib/keys';
import { goalHref, goalWorking, useGoals } from '../lib/goals';
import { useAi } from '../lib/ai';
import { ManyToggle } from './ManyToggle';
import { useCreateEnabled, useExperimental } from '../create/flag';
import { HomeKeepCreating, HomeStartFrom } from './HomeCreate';

/** Starting points whose request is a fixed intent (sent as written: the talking-head recipe, planned by the rules). */
const FIXED_STARTS: MessageKey[] = ['home.idea2Prompt', 'sample.prompt'];

export { platformName };

function kindIcon(p: string) {
  const e = p.toLowerCase().split('.').pop() ?? '';
  if (['mp4', 'mov', 'm4v', 'mkv', 'webm'].includes(e)) return <Video className="ico" />;
  if (['jpg', 'jpeg', 'png', 'webp', 'heic'].includes(e)) return <ImageIcon className="ico" />;
  if (['wav', 'mp3', 'm4a', 'aac', 'flac'].includes(e)) return <Music className="ico" />;
  if (['pdf', 'docx', 'pptx', 'md', 'txt', 'srt', 'vtt'].includes(e)) return <FileText className="ico" />;
  if (!p.includes('.') || p.endsWith('/')) return <Folder className="ico" />;
  return <FileIcon className="ico" />;
}

const base = (p: string) => p.replace(/[\\/]+$/, '').split(/[\\/]/).pop() ?? p;
const isImage = (p: string) => /\.(jpe?g|png|webp)$/i.test(p);
const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

/** Home waits this long for its slowest source before showing what it has. */
const HOME_GIVE_UP_MS = 8000;
/** What Home's own sources last answered in this window: coming back to Home shows them at once (no skeleton) and
 * the fresh answers replace them in place. */
const homeCache: { cal: Awaited<ReturnType<EngineClient['calendar']>> | null; sug: Awaited<ReturnType<EngineClient['homeSuggestions']>> | null; day: string } = { cal: null, sug: null, day: '' };

/** ``startFrom``: opened as #/create (Create's landing is Home's Start from row) - scroll to it. */
export function Home({ startFrom }: { startFrom?: boolean } = {}) {
  const { client } = useEngine();
  const { routes: aiRoutes } = useAi();
  const latest = useRef(client); // the engine restarts onto new models with a new client: retries use the newest
  useEffect(() => {
    latest.current = client;
  }, [client]);
  const ui = useUi();
  const createOn = useCreateEnabled();
  const experimental = useExperimental();
  const { data: hist, reload: reloadHist, requests: openReqs } = useHistory();
  const draft = useMemo(readDraft, []);
  const [prompt, setPrompt] = useState(draft.prompt ?? '');
  const [files, setFiles] = useState<string[]>(draft.files ?? []);
  const importHint = useImportHint(files);
  const reviewFiles = files.filter(reviewable);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const [reviewing, setReviewing] = useState(false);
  const reviewAttached = async () => {
    if (!client || reviewing || !reviewFiles.length) return;
    if (reviewFiles.length > 200) return ui.toast(t('sr.limit'), { error: true });
    const from = location.hash;
    setReviewing(true);
    try {
      const result = await client.sourceReview({ action: 'new', paths: reviewFiles });
      const batch = result.batches[0];
      if (!mounted.current || location.hash !== from) return;
      localStorage.setItem('review-batch', batch.id);
      localStorage.setItem('review-row', batch.rows[0].id);
      go({ name: 'source-review' });
    } catch (e) {
      ui.toast(errText(e), { error: true });
    } finally {
      setReviewing(false);
    }
  };
  const [sent, setSent] = useState(0);
  // a request made before the one-time downloads finished: planned by itself once they are in (and the engine
  // restarted onto them), never against a half-installed speech model
  const [waitDl, setWaitDl] = useState<{ prompt: string; files: string[]; sample: boolean } | null>(null);
  const assets = useAssets();
  const dl = downloadSummary(assets);
  const modelsReady = !assets?.bundled || (dl.state === 'done' && !assets.restartNeeded);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const [platforms, setPlatforms] = useState<string[] | null>(null);
  const [auto, setAuto] = useState(true); // Settings › New projects: autopilot (default) or ask me first
  const [many, setMany] = useState(false); // 「Several videos」: a goal (survey + a group of videos)
  const [originItem, setOriginItem] = useState<string | undefined>(draft.originItem);
  const ta = useRef<HTMLTextAreaElement | null>(null);
  const { data: recent } = useLoad((c) => c.recentPrompts(), [sent]);
  // a goal being read or made, or a request being planned (not a project yet), is work under way: not the first-run
  // page - Home shows it under Running at once
  const { goals: homeGoals } = useGoals();
  const [practice, setPractice] = useState(false);
  const firstRun = !!hist && hist.items.length === 0 && !homeGoals.length && !openReqs.length;
  const wp = useWeekPlan();

  useEffect(() => {
    sessionStorage.setItem(DRAFT, JSON.stringify({ prompt, files, originItem }));
  }, [prompt, files, originItem]);
  useEffect(() => {
    void window.desk.getSettings().then((s) => {
      // her choice, else her accounts' platforms, else the international pair - international first (Create agrees)
      setPlatforms(homePlatforms(s.defaultPlatforms, Object.keys(s.accounts ?? {}).filter((k) => (s.accounts[k] ?? []).length)));
      setSavedPf(s.defaultPlatforms ?? null);
      setAuto(s.autopilot !== false);
    });
  }, []);
  // files dropped anywhere on the window, and 「再来一批」 prefill
  useEffect(() => {
    if (ui.dropped.length) setFiles((f) => [...new Set([...f, ...ui.takeDropped()])]);
  }, [ui.dropped, ui]);
  useEffect(() => {
    if (ui.prefill) {
      setPrompt(ui.prefill);
      setOriginItem(ui.prefillOrigin ?? undefined);
      ui.setPrefill(null);
      setTimeout(() => ta.current?.focus(), 30);
    }
  }, [ui.prefill, ui]);

  const ready = !!(prompt.trim() || files.length);
  /** 「这周的素材 → 一周的帖子」: the files (+ her words) go the week-plan way (plan, make, lay out the week) */
  const startWeek = async () => {
    if (!files.length || wp.busy) return;
    const r = await wp.actions.start(files, prompt.trim());
    if (r) {
      setPrompt('');
      setOriginItem(undefined);
      setFiles([]);
    }
  };
  const submit = async (req?: { prompt: string; files: string[]; sample: boolean }) => {
    const p = req ?? { prompt: prompt.trim(), files, sample: false };
    if (!client || busy || reviewing || !(p.prompt || p.files.length)) return;
    if (!req && files.length && WEEK_WORDS.test(prompt)) return void startWeek();
    if (!modelsReady && p.files.length) {
      setWaitDl(p);
      return;
    }
    setBusy(true);
    // right after the downloads the engine restarts onto the new models: a request that lands in that gap is retried
    // for a few seconds instead of failing
    const tries = req ? 12 : 1;
    try {
      const auto = (await window.desk.getSettings()).autopilot !== false;
      // Let each step use its own route. A project-wide AI override would mask every stage.
      if (!aiRoutes) await window.desk.ai.routes();
      for (let i = 0; ; i++) {
        try {
          const r = await (latest.current ?? client).startIntake(p.prompt, p.files, platforms ?? undefined, getLang(), {
            mode: auto ? 'autopilot' : 'ask',
            sampleName: p.sample ? t('sample.projectName') : undefined,
            // a fixed intent (the sample, the talking-head start as written): no ~2 min planning call
            recipe: p.sample || FIXED_STARTS.some((k) => t(k) === p.prompt.trim()) ? 'talkinghead' : undefined,
            ...(many && !p.sample ? { goal: true } : {}),
        ...(originItem ? { originItem, goal: false } : {}),
          });
          // the request is a project now (All projects lists it): Home is free for the next one
          const name = p.prompt.trim() ? p.prompt.trim().slice(0, 40) + (p.prompt.trim().length > 40 ? '…' : '') : base(p.files[0] ?? '');
          sessionStorage.removeItem(DRAFT);
          setPrompt('');
      setOriginItem(undefined);
          setFiles([]);
          setSent((n) => n + 1);
          setMany(false);
          reloadHist();
          if (r.goal) ui.toast(t('goal.sent'), { action: { label: t('home.sentOpen'), href: goalHref(r.id) }, ms: 8000 });
          else ui.toast(t(auto ? 'home.sent' : 'home.sentAsk', { name }), { action: { label: t('home.sentOpen'), href: selHref(r.id) }, ms: 8000 });
          return;
        } catch (e) {
          if (i + 1 >= tries) throw e;
          await new Promise((res) => setTimeout(res, 1500));
        }
      }
    } catch (e) {
      ui.toast(errText(e), { error: true });
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    if (waitDl && modelsReady && client) {
      const p = waitDl;
      setWaitDl(null);
      void submit(p);
    }
  }, [waitDl, modelsReady, client]); // eslint-disable-line react-hooks/exhaustive-deps
  /** "Try with a sample": the built-in recording + a ready request, planned at once (a real batch, real engine). */
  const trySample = async () => {
    if (!client) return;
    try {
      const s = await client.sample();
      if (!s.available || !s.path) {
        ui.toast(t('sample.unavailable'), { error: true });
        return;
      }
      const p = { prompt: t('sample.prompt'), files: [s.path], sample: true };
      setPrompt(p.prompt);
      setFiles(p.files);
      await submit(p);
    } catch (e) {
      ui.toast((e as Error).message, { error: true });
    }
  };
  const addFiles = async (kind: 'files' | 'folder') => {
    const got = kind === 'files' ? await window.desk.openFiles('any') : [await window.desk.openFolder()].filter((x): x is string => !!x);
    if (got.length) setFiles((f) => [...new Set([...f, ...got])]);
  };
  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setOver(false);
    const paths = [...e.dataTransfer.files].map((f) => window.desk.pathForFile?.(f) ?? '').filter(Boolean);
    if (paths.length) setFiles((f) => [...new Set([...f, ...paths])]);
    // App Store (Lite) build: a drop is readable for this launch only - ask once to keep it (no-op elsewhere)
    if (paths.length && IS_LITE) void window.desk.grantAccess?.(paths).catch(() => undefined);
  };
  // the chip is this request's choice; her default changes only through "Make this my default"
  const [savedPf, setSavedPf] = useState<string[] | null>(null);
  const savePlatforms = (v: string[]) => setPlatforms(v);
  const makeDefault = (v: string[]) => {
    if (!v.length) return;
    setSavedPf(v);
    void window.desk.setSettings({ defaultPlatforms: v.slice(0, 8) }).catch(() => undefined);
  };
  const fill = (p: string) => {
    setPrompt(p);
    setTimeout(() => {
      ta.current?.focus();
      ta.current?.setSelectionRange(p.length, p.length);
    }, 20);
  };

  const planning = false;
  return (
    <div className="scroll ux-home" data-testid="home">
      <ArtBand className="home" testId="home-art" />
      <div className="pg">
        {!planning && (
          <div className={`ux-hello ${firstRun ? 'first' : ''}`}>
            <h1>{firstRun ? t('home.titleFirst') : t('home.title')}</h1>
            {firstRun && <p className="muted">{t('home.firstLead')}</p>}
          </div>
        )}
        <HomeTools />
        <div
          className={`ux-composer ${over ? 'over' : ''} ${prompt ? 'typing' : ''}`}
          data-own-drop
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={onDrop}
          data-testid="composer"
        >
          <textarea
            ref={ta}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder={firstRun ? t('home.placeholderFirst') : t('home.placeholderDrop')}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                void submit();
              }
            }}
            rows={2}
            data-testid="composer-input"
          />
          {files.length > 0 && (
            <div className="files" data-testid="composer-files">
              {files.map((f) => (
                <span key={f} className="file" title={f}>
                  <span className="ic">{isImage(f) ? <img src={window.desk.mediaUrl(f)} alt="" /> : kindIcon(f)}</span>
                  <span className="clamp1">{base(f)}</span>
                  {!planning && (
                    <button className="x" onClick={() => setFiles(files.filter((x) => x !== f))} aria-label={t('c.remove')}>
                      <X className="ico" />
                    </button>
                  )}
                </span>
              ))}
            </div>
          )}
          {reviewFiles.length > 0 && (
            <button type="button" className="btn sm" data-testid="review-attached" disabled={!client || busy || reviewing || !!waitDl} onClick={() => void reviewAttached()}>
              <Scissors className="ico" />
              {reviewing ? t('sr.importing') : t('sr.fromDraft', { n: reviewFiles.length })}
            </button>
          )}
          {!planning && importHint && (
            <div className="ux-import-hint" data-testid="composer-import-hint">
              <Film className="ico" />
              <span data-tip={t('im.hintTip')}>{t('im.hint', { n: importHint.counts.finished })}</span>
              <button className="btn sm primary" onClick={() => (openImport(files), setFiles([]))} data-testid="composer-import">
                {t('im.go')}
              </button>
            </div>
          )}
          {!planning && (
            <div className="foot">
              <button
                className="btn icon lg ux-attach"
                onClick={(e) => {
                  const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
                  ui.menu({ clientX: r.left, clientY: r.bottom + 6 }, [
                    { label: t('home.addFiles'), icon: <Plus className="ico" />, run: () => addFiles('files'), testId: 'add-files' },
                    { label: t('home.addFolder'), icon: <FolderOpen className="ico" />, run: () => addFiles('folder'), testId: 'add-folder' },
                    { label: t('im.menu'), icon: <Film className="ico" />, run: () => void pickImport(), testId: 'composer-import-menu' },
                    // write a script / episodes (Create), the recorder opens from its lines
                    ...(experimental ? [{ label: t('create.start.script'), icon: <Clapperboard className="ico" />, run: () => (location.hash = href({ name: 'create', path: ['new'] })), testId: 'composer-create' }] : []),
                    // the built-in recording, to see the whole way once (first run has its own card)
                    ...(firstRun ? [] : [{ label: t('sample.try'), icon: <Play className="ico" />, run: () => void trySample(), testId: 'idea-sample' }, { label: t('lab.lesson'), icon: <Play className="ico" />, run: () => setPractice(true) }]),
                  ]);
                }}
                aria-label={t('home.attach')}
                data-tip={t('home.attachTip')}
                data-testid="composer-attach"
              >
                <Paperclip className="ico" />
              </button>
              <PlatformChip value={platforms} onChange={savePlatforms} saved={savedPf} onMakeDefault={makeDefault} />
              <ManyToggle on={many} onChange={setMany} />
              {createOn && <ReferenceButton update={setPrompt} />}
              <span className="sp" />
              <button className={`btn lg ux-make ${ready ? 'primary' : ''}`} disabled={busy || reviewing || !ready || !!waitDl} onClick={() => void submit()} data-testid="make-plan">
                <Sparkles className="ico" />
                {auto ? t('home.submitAuto') : t('home.submit')}
                <kbd className="ux-kbdin" aria-hidden>
                  {keyHint('⌘↵')}
                </kbd>
              </button>
            </div>
          )}
        </div>
        <HomeStartFrom scrollTo={startFrom} onPick={fill} />
        {!planning && files.length > 0 && !wp.plan && (
          <div className="ux-weekrow">
            <button className="ux-weekchip" onClick={() => void startWeek()} disabled={wp.busy} title={t('wp.makeHint')} data-testid="home-week">
              <CalendarDays className="ico" />
              {t('wp.make')}
            </button>
          </div>
        )}
        {!planning && wp.plan && <WeekPlanCard wp={wp} where="home" />}
        {(recent?.length ?? 0) > 0 && !planning && !firstRun && (
          <span className="sr" data-testid="recent-prompts">
            {recent!.map((r) => r.prompt).join(' · ')}
          </span>
        )}
        {waitDl && !planning && (
          <div className="col" style={{ gap: 8, marginTop: 12 }} data-testid="home-wait-models">
            <DownloadStrip status={assets} />
            <div className="row">
              <span className="muted small">{waitDl.sample ? t('sample.waitModels') : t('home.waitModels')}</span>
              <span className="sp" />
              <button className="btn ghost sm" onClick={() => setWaitDl(null)}>
                {t('home.waitCancel')}
              </button>
            </div>
          </div>
        )}
        <HomeKeepCreating />
        {!planning && !waitDl && (firstRun || practice ? <FirstRunSample expanded={practice} close={() => setPractice(false)} onOwn={() => { setPractice(false); ta.current?.focus(); void pickImport(); }} onSample={() => void trySample()} /> : <Below fill={fill} addFile={(f) => setFiles((x) => [...new Set([...x, f])])} />)}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- the platform chip (this request; default on demand)
/** The platforms of THIS request. Changing them never changes her default: "Make this my default" does, explicitly
 * (``saved`` = her default, ``onMakeDefault`` saves the current choice as it). */
export function PlatformChip({ value, onChange, saved, onMakeDefault }: { value: string[] | null; onChange: (v: string[]) => void; saved?: string[] | null; onMakeDefault?: (v: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    window.addEventListener('mousedown', close);
    window.addEventListener('keydown', esc);
    return () => {
      window.removeEventListener('mousedown', close);
      window.removeEventListener('keydown', esc);
    };
  }, [open]);
  const ids = orderPlatforms((value ?? []).map((p) => p.split(':')[0]));
  const names = ids.map(platformName);
  const sep = getLang() === 'zh-CN' ? '、' : ', ';
  const label = !ids.length ? t('home.choosePlatforms') : names.length <= 2 ? names.join(sep) : t('home.platformsMore', { a: names.slice(0, 2).join(sep), n: names.length - 2 });
  return (
    <div className="ux-pfchip-wrap" ref={box}>
      <button className={`ux-pfchip ${ids.length ? '' : 'empty'}`} onClick={() => setOpen((o) => !o)} aria-expanded={open} data-testid="composer-platforms">
        {ids.length ? (
          <span className="ux-pfics">
            {ids.slice(0, 5).map((p) => (
              <PlatformIcon key={p} id={p} size={18} />
            ))}
          </span>
        ) : (
          <Plus className="ico" />
        )}
        <span className="clamp1">{label}</span>
        {ids.length > 0 && <ChevronDown className="ico" />}
      </button>
      {open && (
        <div className="ux-pop" data-testid="platform-popover">
          <div className="muted" style={{ marginBottom: 8 }}>
            {t('home.platformsTitle')}
          </div>
          <PlatformPicker multi value={ids} onChange={(v) => onChange(v)} testId="home-pf" />
          {onMakeDefault && ids.length > 0 && !samePlatforms(ids, saved ?? []) && (
            <button className="btn ghost sm" style={{ marginTop: 8 }} onClick={() => onMakeDefault(value ?? [])} data-testid="pf-make-default">
              {t('home.makeDefault')}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function samePlatforms(a: string[], b: string[]): boolean {
  const k = (x: string[]) => [...new Set(x.map((p) => p.split(':')[0]))].sort().join(',');
  return k(a) === k(b);
}

// ---------------------------------------------------------------- first run
/** First run: the built-in recording, to see the whole way once (the four starts sit under the composer). */
function FirstRunSample({ onSample, onOwn, expanded, close }: { expanded: boolean; close: () => void; onOwn: () => void; onSample: () => void }) {
  const { client } = useEngine();
  const [source, setSource] = useState('');
  const [failed, setFailed] = useState(false);
  const preview = async () => {
    try {
      const sample = await client?.sample();
      if (!sample?.available || !sample.path) throw new Error();
      setSource(window.desk.mediaUrl(sample.path));
    } catch { setFailed(true); }
  };
  useEffect(() => {
    if (expanded && client) void preview();
  }, [expanded, client]); // eslint-disable-line react-hooks/exhaustive-deps
  return (<div>
    {expanded && <button className="btn ghost" onClick={close}>{t('lab.close')}</button>}
    <button className="card ux-start ux-sample" onClick={onSample} data-testid="home-sample">
      <span className="ic">
        <Play className="ico lg" />
      </span>
      <span>
        <b>{t('sample.tryTitle')}</b>
        <span className="muted">{t('sample.trySub')}</span>
      </span>
      <span className="sp" />
      <span className="btn primary">{t('sample.try')}</span>
    </button>
    {failed ? <span role="alert">{t('sample.unavailable')}</span> : source ?
      <FirstCut onSample={onSample} source={source} onOwn={() => { setSource(''); onOwn(); }} onError={() => setFailed(true)} /> :
      <button type="button" className="btn ghost sm" onClick={() => void preview()} data-testid="sample-preview">
        <Play className="ico" />{t('lab.lesson')}
      </button>}
    </div>
  );
}

// ---------------------------------------------------------------- below the composer
/** Triage: the chips, the Inbox, what runs, what goes out today - held on a skeleton until every source has
 * answered (then kept: later changes update in place, nothing pops in). Without the Studio the Continue tiles too
 * (with it, All projects is the workbench and Home does not repeat it). */
function Below({ fill, addFile }: { fill: (p: string) => void; addFile: (path: string) => void }) {
  const { data, live, requests, requestsLoaded = true } = useHistory();
  const inbox = useInbox();
  const studio = useStudioEnabled();
  const st = useStudioData();
  // goal mode: a group of videos being read / made is one card in Running (its own jobs are not repeated)
  const { goals } = useGoals();
  const runGoals = useMemo(() => goals.filter(goalWorking), [goals]);
  const { subscribe } = useEngine();
  const { data: calNow, error: calErr, reload: reloadCal } = useLoad((c) => c.calendar(today()), []);
  const { data: sugNow, error: sugErr } = useLoad((c) => c.homeSuggestions(), [data?.items.length]);
  if (homeCache.day !== today()) Object.assign(homeCache, { cal: null, sug: null, day: today() });
  if (calNow) homeCache.cal = calNow;
  if (sugNow) homeCache.sug = sugNow;
  const cal = calNow ?? homeCache.cal;
  const sug = sugNow ?? homeCache.sug;
  useEffect(() => subscribe((e) => void (e.type === 'calendar' && reloadCal())), [subscribe]); // eslint-disable-line react-hooks/exhaustive-deps
  const mine = useMyPlatforms();
  const pick = useChipAction(fill, addFile);
  const items = useMemo(() => data?.items ?? [], [data]);
  const now = Date.now();
  const todays = (cal?.posts ?? []).filter((p) => p.at.slice(0, 10) === today());
  const next = (cal?.posts ?? []).find((p) => p.state !== 'posted' && new Date(p.at).getTime() > now);
  const cards = useMemo(() => {
    const ids = new Set(goals.map((g) => g.id));
    const mine = (x: { goal?: string | null } | undefined) => !!x?.goal && ids.has(x.goal);
    return runCards(studio ? st.rows.filter((r) => !mine(r.i) && !mine(r.r)) : null, live.filter((i) => !mine(i)), requests.filter((r) => !mine(r)));
  }, [studio, st.rows, live, requests, goals]);
  const waiting = items.filter((i) => i.queued).length;
  // made and not scheduled or posted yet: one tile each with its next step (a goal's videos stay in its group)
  const ready = useMemo<ReadyTileModel[]>(() => {
    const ids = new Set(goals.map((g) => g.id));
    const ofGoal = (i: HistoryItem | undefined) => !!i?.goal && ids.has(i.goal);
    if (studio)
      return st.rows
        .filter((r) => r.group === 'ready' && r.kind !== 'request' && !r.header && !ofGoal(r.i))
        .sort((a, b) => b.at - a.at)
        .map((r) => ({
          key: r.key,
          title: r.kind === 'clip' ? plainClip(r.title, r.i ?? { name: r.project }, r.pos) : plainProject(r.i ?? { name: r.title }),
          thumb: r.thumb,
          duration: r.duration,
          href: rowHref(r),
          // checked already (approved / packaged): publishing is what is left, else she looks at it first
          publish: r.clipState === 'approved' || r.clipState === 'packaged',
        }));
    return items
      .filter((i) => !ofGoal(i) && i.kind === 'project' && itemPipeline(i, cal?.posts ?? []).state === 'ready')
      .map((i) => ({ key: i.id, title: plainProject(i), thumb: i.thumb ?? null, duration: null, href: projectHref(i.id), publish: false }));
  }, [studio, st.rows, items, cal, goals]);
  const readyIds = useMemo(() => new Set(ready.map((r) => r.key)), [ready]);
  const signals = useMemo(() => homeSignals(sug ?? null, items, cal?.posts ?? [], mine), [sug, items, cal, mine]);
  const waits = [!data && 'history', !requestsLoaded && 'requests', !inbox.loaded && 'inbox', cal === null && calErr === null && 'calendar', sug === null && sugErr === null && 'suggestions', studio && !st.ready && 'videos'].filter(Boolean) as string[];
  // everything already known (Home seen before in this window, the app's lists loaded): no skeleton at all
  const [settled, setSettled] = useState(() => !waits.length);
  useEffect(() => {
    if (!waits.length && !settled) setSettled(true);
  }, [waits.length, settled]);
  // a source that never answers does not hold the page for ever (what did answer shows)
  useEffect(() => {
    if (settled || !data) return;
    const tm = window.setTimeout(() => setSettled(true), HOME_GIVE_UP_MS);
    return () => window.clearTimeout(tm);
  }, [settled, !!data]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!settled) return <HomeSkeleton waits={waits} />;
  const quiet = !inbox.items.length && !cards.length && !runGoals.length && !ready.length;
  return (
    <>
      <HomeChips signals={signals} onPick={pick} />
      <DueBanner />
      <HomeInbox items={inbox.items} />
      <HomeRunning cards={cards} waiting={waiting} goals={runGoals} />
      <HomeReady tiles={ready} studio={studio} />
      {quiet && <AllClear next={next ?? null} />}
      <HomeGoingOut posts={todays} />
      {!studio && items.length > 0 && (
        <section className="ux-sec" data-testid="home-continue">
          <div className="ux-sech">
            <h2>{t('home.continue')}</h2>
            <span className="sp" />
            <a className="ux-link" href={href({ name: 'projects' })}>
              {t('home.allProjects')} <ArrowRight className="ico" />
            </a>
          </div>
          <div className="ux-tiles">
            {items
              .filter((i) => i.live?.state !== 'running' && !readyIds.has(i.id))
              .slice(0, 5)
              .map((i) => (
                <ContinueTile key={i.id} i={i} />
              ))}
          </div>
        </section>
      )}
      {!items.length && !requests.length && !runGoals.length && <Empty title={t('projects.empty')} hint={t('home.firstTime')} />}
    </>
  );
}

interface ReadyTileModel {
  key: string;
  title: string;
  thumb: string | null;
  duration: number | null;
  href: string;
  publish: boolean;
}

/** Made, not scheduled yet: the video, and the one thing to do next (look at it, or publish it once checked). */
function HomeReady({ tiles, studio }: { tiles: ReadyTileModel[]; studio: boolean }) {
  if (!tiles.length) return null;
  return (
    <section className="ux-sec" data-testid="home-ready">
      <div className="ux-sech">
        <h2>{t('home.readyTitle')}</h2>
        <span className="muted">{tiles.length}</span>
        <span className="sp" />
        <a className="ux-link" href={studio ? `${href({ name: 'studio' })}?f=ready` : href({ name: 'projects' })}>
          {t('home.readyAll')} <ArrowRight className="ico" />
        </a>
      </div>
      <div className="ux-runs ux-tilegrid">
        {tiles.slice(0, 6).map((x) => (
          <a key={x.key} className="card ux-run" href={x.href} data-testid="home-ready-tile" data-key={x.key}>
            <Thumb src={x.thumb} ratio="9/16" className="ux-runth" />
            <div className="tx">
              <b className="clamp1">{x.title}</b>
              <span className="muted clamp1">{[x.duration ? fmtClock(x.duration) : null, t('home.readyLine')].filter(Boolean).join(' · ')}</span>
              <span className={`btn ${x.publish ? 'primary' : ''} ux-readygo`} data-testid="home-ready-action" data-action={x.publish ? 'publish' : 'review'}>
                {t(x.publish ? 'home.readyPublish' : 'home.readyReview')}
              </span>
            </div>
          </a>
        ))}
      </div>
    </section>
  );
}

function AllClear({ next }: { next: CalendarPost | null }) {
  const when = next ? (next.at.slice(0, 10) === today() ? t('home.todayAt', { time: fmtTime(next.at) }) : new Date(next.at).getTime() - Date.now() < 2 * 86400000 ? t('home.tomorrowAt', { time: fmtTime(next.at) }) : fmtAgo(new Date(next.at).getTime() / 1000)) : null;
  return (
    <div className="card ux-clear" data-testid="home-all-clear">
      <span className="ok">
        <Check className="ico" />
      </span>
      <span className="tx">
        <b>{t('home.allClear')}</b> {t('home.allClearLine')}
        {next && when ? ` ${t('home.nextPost', { when, platform: platformName(next.platform) })}` : ''}
      </span>
      <span className="sp" />
      <a className="ux-link" href={href({ name: 'calendar' })}>
        {t('home.calendar')} <ArrowRight className="ico" />
      </a>
    </div>
  );
}

function ContinueTile({ i }: { i: HistoryItem }) {
  const inbox = useInbox();
  const s = itemStatus(i);
  const asks = inbox.items.filter((x) => x.project.id === i.id && x.kind !== 'failed').length;
  const left = i.counts ? i.counts.total - Math.max(i.counts.done, i.counts.approved) : 0;
  const line =
    i.live?.state === 'running'
      ? [t('status.running'), liveText(i.live) || liveStep(i.live)].filter(Boolean).join(' · ')
      : asks
        ? t('home.tile.asks', { n: asks })
        : left > 0 && i.counts.total
          ? t('home.sug.left', { n: left })
          : s === 'done'
            ? t('home.tile.ready')
            : fmtAgo(i.updated);
  const typeKey = `type.${i.type ?? 'other'}`;
  const typ = tk(typeKey) === typeKey ? t('type.other') : tk(typeKey);
  return (
    <a className="ux-tile" href={projectHref(i.id)} data-testid="project-card">
      <div className="ux-tileth">
        <TileThumb i={i} />
        <span className="ux-badge">
          {typ}
          {i.counts?.total ? ` · ${Math.max(i.counts.done, i.counts.approved)}/${i.counts.total}` : ''}
        </span>
      </div>
      <b className="clamp1">{plainProject(i)}</b>
      <span className="muted clamp1 ux-tline">
        <i className={`dot ${asks ? 'you' : s ?? ''}`} />
        {line}
      </span>
    </a>
  );
}

/** Project card used in 全部项目 (the whole card is the link). */
/** ``note`` replaces the "updated" date (the archived date under 已归档). */
export function ProjectTile({ i, onContext, note, posts }: { i: HistoryItem; onContext?: (e: React.MouseEvent) => void; note?: string; posts?: CalendarPost[] }) {
  const inbox = useInbox();
  const raw = itemStatus(i);
  const asks = inbox.items.some((x) => x.project.id === i.id && x.kind !== 'failed');
  // the control room's words: needs you while the inbox holds a question for it; scheduled / out once it has posts
  const s = (raw === 'done' || raw === 'run') && asks ? 'you' : raw;
  const p = posts ? itemPipeline(i, posts, asks) : null;
  const label = s === 'done' && p && (p.state === 'scheduled' || p.state === 'out') ? t(`hub.s.${p.state}`) : undefined;
  const typeKey = `type.${i.type ?? 'other'}`;
  return (
    <a className="pcard" href={projectHref(i.id)} onContextMenu={onContext} data-testid="project-card">
      <TileThumb i={i} />
      <div className="t clamp1">{plainProject(i)}</div>
      <div className="meta">
        <span className="clamp1">
          {tk(typeKey) === typeKey ? t('type.other') : tk(typeKey)} · {note ?? fmtAgo(i.updated)}
        </span>
        <StatusPill s={s} label={label} />
      </div>
      <LiveCardLine live={i.live} />
      <ArrowRight className="sr" />
    </a>
  );
}

const thumbCache = new Map<string, { covers: (string | null)[]; cells: ('rendering' | 'queued' | null)[]; video: string | null }>();

function TileThumb({ i }: { i: HistoryItem }) {
  const { client } = useEngine();
  const key = i.id + (i.updated ?? '');
  const [m, setM] = useState(thumbCache.get(key) ?? null);
  useEffect(() => {
    if (!client || m) return;
    let alive = true;
    client
      .clips(i.id)
      .then((d) => {
        const main = d.clips.filter((c) => !c.extra);
        const val = {
          covers: main.slice(0, 4).map((c) => c.cover),
          cells: main.slice(0, 4).map((c) => (c.state === 'running' ? 'rendering' : c.state === 'queued' ? 'queued' : null)) as ('rendering' | 'queued' | null)[],
          video: main.find((c) => c.files.length)?.files[0]?.path ?? null,
        };
        thumbCache.set(key, val);
        if (alive) setM(val);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [client, i.id, key, m]);
  const covers = (m?.covers ?? []).filter(Boolean);
  if (m && covers.length >= 2 && (m.covers.length === covers.length || m.cells.some(Boolean))) return <Mosaic srcs={m.covers} cells={m.cells} />;
  const src = covers[0] ?? i.thumb;
  return <Thumb src={src} video={src ? null : m?.video} />;
}

