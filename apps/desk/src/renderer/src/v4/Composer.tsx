import { ReferenceButton } from './ReferenceStudy';
// ＋ New video (2026-10 review steps 6-7): Home's composer as one component - say it, drop files (anywhere on the
// window), pick the platforms, ⌘↵ - plus the other ways to start that used to live on their own pages: record
// yourself, a series / storyboard (Create), the sample. The request becomes a row of the Studio at once (planned and
// run on autopilot unless Settings says "Ask me first") and the box is free for the next one.
import { useEffect, useRef, useState } from 'react';
import { CalendarDays, Film, Clapperboard, Circle, FolderOpen, MoreHorizontal, Paperclip, Play, Plus, Sparkles } from 'lucide-react';
import { WEEK_WORDS } from '../../../shared/weekPlan';
import { homePlatforms } from '../../../shared/platforms';
import { IS_LITE } from '../../../shared/edition';
import { getLang, t } from '../i18n';
import { AttachedFiles } from './AttachedFiles';
import { useEngine } from '../lib/engine';
import { useHistory } from '../lib/history';
import { keyHint } from '../lib/keys';
import { href } from '../lib/router';
import { useCreateEnabled, useExperimental } from '../create/flag';
import { useWeekPlan } from '../weekplan/useWeekPlan';
import { PlatformChip } from './Home';
import { ManyToggle } from './ManyToggle';
import { useAi } from '../lib/ai';
import { errText } from './msg';
import { useUi } from './ui';
import { openImport, pickImport, useImportHint } from './imports/Import';

const base = (p: string) => p.replace(/[\\/]+$/, '').split(/[\\/]/).pop() ?? p;
const DRAFT = 'v4.composer';

export function Composer({ compact = false, autoFocus = false, onSent, onClose }: { compact?: boolean; autoFocus?: boolean; onSent?: (id: string, goal?: boolean) => void; onClose?: () => void }) {
  const { client } = useEngine();
  const { routes: aiRoutes } = useAi();
  const ui = useUi();
  const { reload: reloadHist } = useHistory();
  const createOn = useCreateEnabled();
  const experimental = useExperimental();
  const wp = useWeekPlan();
  const draft = (() => {
    try {
      return JSON.parse(sessionStorage.getItem(DRAFT) ?? '{}') as { prompt?: string; files?: string[]; reviewPlan?: boolean; originItem?: string };
    } catch {
      return {};
    }
  })();
  const [originItem, setOriginItem] = useState<string | undefined>(draft.originItem);
  const [prompt, setPrompt] = useState(draft.prompt ?? '');
  const [reviewPlan, setReviewPlan] = useState(draft.reviewPlan ?? false);
  const [files, setFiles] = useState<string[]>(draft.files ?? []);
  const [platforms, setPlatforms] = useState<string[] | null>(null);
  const [savedPf, setSavedPf] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const [many, setMany] = useState(false);
  const ta = useRef<HTMLTextAreaElement | null>(null);
  useEffect(() => sessionStorage.setItem(DRAFT, JSON.stringify({ prompt, files, reviewPlan, originItem })), [prompt, files, reviewPlan, originItem]);
  useEffect(() => {
    // her choice, else her accounts' platforms, else the international pair - international first (as on Home)
    void window.desk.getSettings().then((s) => {
      setPlatforms(homePlatforms(s.defaultPlatforms, Object.keys(s.accounts ?? {}).filter((k) => (s.accounts[k] ?? []).length)));
      setSavedPf(s.defaultPlatforms ?? null);
    });
  }, []);
  useEffect(() => {
    if (autoFocus) window.setTimeout(() => ta.current?.focus(), 30);
  }, [autoFocus]);
  // files dropped anywhere on the window land here
  useEffect(() => {
    if (ui.dropped.length) setFiles((f) => [...new Set([...f, ...ui.takeDropped()])]);
  }, [ui.dropped, ui]);

  useEffect(() => {
    if (ui.prefill) {
      setPrompt(ui.prefill);
      setReviewPlan(ui.prefillReview);
      setOriginItem(ui.prefillOrigin ?? undefined);
      ui.setPrefill(null);
    }
  }, [ui.prefill, ui]);

  const ready = !!(prompt.trim() || files.length);
  // what she dropped are finished videos (made here or anywhere): editing them again is one click away
  const importHint = useImportHint(files);
  const importNow = () => {
    openImport(files);
    setFiles([]);
  };
  const send = async (p: { prompt: string; files: string[]; sample?: boolean }) => {
    if (!client || busy || !(p.prompt || p.files.length)) return;
    if (!p.sample && p.files.length && WEEK_WORDS.test(p.prompt)) {
      if (await wp.actions.start(p.files, p.prompt)) {
        setPrompt('');
      setOriginItem(undefined);
        setFiles([]);
      }
      return;
    }
    setBusy(true);
    try {
      const auto = (await window.desk.getSettings()).autopilot !== false && !reviewPlan;
      // A project-wide default would hide the configured route of each later step.
      if (!aiRoutes) await window.desk.ai.routes();
      const r = await client.startIntake(p.prompt, p.files, platforms ?? undefined, getLang(), {
        mode: auto ? 'autopilot' : 'ask',
        sampleName: p.sample ? t('sample.projectName') : undefined,
        // a fixed intent (the sample): no planning call
        recipe: p.sample ? 'talkinghead' : undefined,
        ...(many && !p.sample ? { goal: true } : {}),
        ...(originItem ? { originItem, goal: false } : {}),
      });
      sessionStorage.removeItem(DRAFT);
      setPrompt('');
      setOriginItem(undefined);
      setReviewPlan(false);
      setFiles([]);
      setMany(false);
      reloadHist();
      const name = p.prompt.trim() ? p.prompt.trim().slice(0, 40) + (p.prompt.trim().length > 40 ? '…' : '') : base(p.files[0] ?? '');
      ui.toast(r.goal ? t('goal.sent') : t(auto ? 'home.sent' : 'home.sentAsk', { name }));
      onSent?.(r.id, !!r.goal);
    } catch (e) {
      ui.toast(errText(e), { error: true });
    } finally {
      setBusy(false);
    }
  };
  const submit = () => {
    void send({ prompt: prompt.trim(), files });
  };
  const sample = async () => {
    if (!client) return;
    try {
      const s = await client.sample();
      if (!s.available || !s.path) return ui.toast(t('sample.unavailable'), { error: true });
      await send({ prompt: t('sample.prompt'), files: [s.path], sample: true });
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
    if (paths.length && IS_LITE) void window.desk.grantAccess?.(paths).catch(() => undefined);
  };
  // the chip is this request's choice; her default changes only through "Make this my default"
  const savePlatforms = (v: string[]) => setPlatforms(v);
  const makeDefault = (v: string[]) => {
    if (!v.length) return;
    setSavedPf(v);
    void window.desk.setSettings({ defaultPlatforms: v.slice(0, 8) }).catch(() => undefined);
  };
  const more = (e: React.MouseEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    ui.menu({ clientX: r.left, clientY: r.bottom + 6 }, [
      { label: t('home.addFiles'), icon: <Plus className="ico" />, run: () => addFiles('files'), testId: 'add-files' },
      { label: t('home.addFolder'), icon: <FolderOpen className="ico" />, run: () => addFiles('folder'), testId: 'add-folder' },
      { label: t('im.menu'), icon: <Film className="ico" />, run: () => void pickImport(), testId: 'composer-import-menu' },
      ...(files.length ? [{ label: t('wp.make'), icon: <CalendarDays className="ico" />, run: () => void wp.actions.start(files, prompt.trim()).then((ok) => ok && (setPrompt(''), setFiles([]))), testId: 'composer-week' }] : []),
      ...(experimental ? [{ label: t('create.start.script'), icon: <Clapperboard className="ico" />, run: () => (location.hash = href({ name: 'create', path: ['new'] })), testId: 'composer-create' }] : []),
      { label: t('sample.try'), icon: <Play className="ico" />, run: () => void sample(), testId: 'composer-sample' },
    ]);
  };
  return (
    <div
      className={`ux-composer ${compact ? 'compact' : ''} ${over ? 'over' : ''} ${prompt ? 'typing' : ''}`}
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
        placeholder={t('home.placeholderDrop')}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            submit();
          }
          if (e.key === 'Escape' && onClose) {
            e.stopPropagation();
            onClose();
          }
        }}
        rows={2}
        data-testid="composer-input"
      />
      {files.length > 0 && <AttachedFiles files={files} onChange={setFiles} />}
      {importHint && (
        <div className="ux-import-hint" data-testid="composer-import-hint">
          <Film className="ico" />
          <span data-tip={t('im.hintTip')}>{t('im.hint', { n: importHint.counts.finished })}</span>
          <button className="btn sm primary" onClick={importNow} data-testid="composer-import">
            {t('im.go')}
          </button>
        </div>
      )}
      <div className="foot">
        <button className="btn icon ux-attach" onClick={() => void addFiles('files')} aria-label={t('home.attach')} data-tip={t('home.attachTip')} data-testid="composer-attach">
          <Paperclip className="ico" />
        </button>
        {createOn && (
          <a className="btn ghost sm ux-rec" href={href({ name: 'create', path: ['record'] })} data-tip={t('create.start.recordTip')} data-testid="composer-record">
            <Circle className="ico rec" />
            {t('st.record')}
          </a>
        )}
        <PlatformChip value={platforms} onChange={savePlatforms} saved={savedPf} onMakeDefault={makeDefault} />
        <ManyToggle on={many} onChange={setMany} compact={compact} />
        {createOn && <ReferenceButton update={setPrompt} />}
        <button className="btn ghost icon sm" onClick={more} aria-label={t('st.more')} data-tip={t('st.more')} data-testid="composer-more">
          <MoreHorizontal className="ico" />
        </button>
        <span className="sp" />
        <span className="ux-kbdhint" aria-hidden>
          {keyHint('⌘↵')}
        </span>
        <button className={`btn ux-make ${ready ? 'primary' : ''}`} disabled={busy || !ready} onClick={submit} data-testid="make-plan">
          <Sparkles className="ico" />
          {reviewPlan ? t('resize.planAction') : t('home.submitAuto')}
        </button>
      </div>
    </div>
  );
}
