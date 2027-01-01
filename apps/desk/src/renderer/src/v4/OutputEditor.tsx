import { createPortal } from 'react-dom';
import { useAskAiEdits } from '../lib/prefs';
import { StyleStudio } from './StyleStudio';
// 二次编辑, chat-first (ux/CHAT_EDIT.md direction C) + text-based editing (ux/text-edit): the video on top, the lower
// pane under it - Transcript (Descript mode: select words, Delete = cut, effective at once: the preview skips it and a
// burst of deletes is saved as one step by itself a moment later, with Undo - ux/fewer-steps) or Timeline - with a
// resizable split (⌘1 / ⌘2 / ⌘3, drag, double-click), and 「和 AI 一起改」 a column on the right (320-560 px, ⌘\ folds
// it) where every change is a card. A breadcrumb says where the clip lives; arriving from the Inbox pins the question
// in the chat, and "Review all in a row" adds the triage bar. Today's panels (裁剪 / 字幕 / 效果 / 标题与封面 / 导出)
// live on in the optional 「精确编辑」 drawer (E). One filled button on screen: a draft's 应用 when AI edits wait for
// her (Settings: ask before applying AI edits), else 导出 - or, for a take from Record yourself, Finish — make my video.
// Pickups (ux/record/pickups): select words in the transcript -> Re-record (R) / Add after (⇧R) -> the player turns
// into the camera (PickupStage) -> the pickup is spliced in as one undo step and marked in the transcript.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { AlertTriangle, ArrowLeft, CalendarClock, ChevronDown, ChevronRight, Contrast, GanttChart, Music, PanelRight, Redo2, Scissors, SkipForward, SlidersHorizontal, Sparkle, Sparkles, Square, Trash2, Type, Undo2, Upload, X, ZoomIn } from 'lucide-react';
import type { ChatDoc } from '../../../shared/chatEdit';
import { CaptionDelivery } from './CaptionDelivery';
import { CaptionTerms } from './CaptionTerms';
import { EngineError } from '../../../shared/engineClient';
import type { ClipFile, EditOp, EffectDef, InboxItem, OutputDoc } from '../../../shared/v04';
import { fmtClock, fmtLen, getLang, t, type MessageKey } from '../i18n';
import { useEngine, useLoad } from '../lib/engine';
import { useHistory } from '../lib/history';
import { useInbox } from '../lib/inbox';
import { asksFor } from '../lib/studio';
import { previewDoc } from '../lib/outputs';
import { snapEdge } from '../lib/timeline';
import { goalHref } from '../lib/goals';
import { projectHref, selHref, triageStep, useTriageState } from '../lib/nav';
import { go, useRouteQuery } from '../lib/router';
import { markers, type Primary } from '../lib/chatEdit';
import { AutoCommit, COMMIT_DELAY_MS, draftKey, draftsKey, loadDrafts, storeCommitted, subtractDrafts, useTextCuts } from '../lib/textCuts';
import { defaultTab, draftOps, draftSpans, findTranscript, fixInCue, hasDrafts, joinWords, keepToCuts, keptSeconds, keptTime, segments, wordRuns, type Drafts } from '../lib/transcript';
import { CHAT_MAX, CHAT_MIN, MIN_LOWER, MIN_STAGE, PRESETS, useSplit, type LowerTab } from '../lib/useSplit';
import { useBox, usePane } from '../lib/panes';
import { Splitter } from './Splitter';
import { ChatPanel, type ChatApi } from './chat/ChatPanel';
import { Empty, media, Sk } from './kit';
import { CoverPoster, posterLook } from './CoverPoster';
import { VersionSwitcher, type OtherPick } from './VersionSwitcher';
import { langName, useLangVersions } from '../lib/langVersions';
import { platformName as pfName } from '../lib/platformName';
import { EXPORT_PLATFORMS } from '../../../shared/chatEdit';
import { editedFiles, transcriptNeedsSource, versionFor } from '../lib/versions';
import { LowerPane } from './LowerPane';
import { effectLabel, emsg, errText, humanizeParam, setEffectLabels } from './msg';
import { ClipTitle } from './ClipTitle';
import { DecidedCard } from './DecidedCard';
import { PinnedQuestion } from './PinnedQuestion';
import { ShareButton } from './ShareDialog';
import { FacePick } from './FacePick';
import { Player, type PlayerApi } from './Player';
import { Timeline } from './Timeline';
import { ShotPop, useClipShots } from './ShotLane';
import { TriageBar } from './TriageBar';
import { MarksChips } from './transcript/MarksMenu';
import { CutStatus, type CutSave } from './transcript/CutStatus';
import { TranscriptPane, type TranscriptApi } from './transcript/TranscriptPane';
import { useStrip, useTranscribe } from '../lib/timelineMedia';
import { isTyping, useUi } from './ui';
import { useCreateEnabled } from '../create/flag';
import { useActiveTime } from '../lib/ledger';
import { AutoCleanCard } from './pickup/AutoCleanCard';
import { PickupStage } from './pickup/PickupStage';
import { FinishButton, TakesMenu } from './pickup/RecordingBar';
import { restoreOps, spotOf, type Spot } from './pickup/pickupModel';
import '../theme/uxcore.css';
import './transcript/transcript.css';
import { keyHint } from '../lib/keys';
import { useAutoRender } from '../lib/autoRender';
import { plainProject } from '../lib/plainTitle';
import { ClipImported } from './imports/ClipImported';
import { CaptionLooks, ClipCopyRewrite, ClipCovers, ClipFill, ClipInfoPanel, ClipScheduleView, ClipVisualsRedo, ClipVoice, RenderPill, SchedulePicker, useClipSchedule } from './ClipInfo';
import { ProjectAIPanel } from './ProjectAIPanel';

// cover, captions, versions and export live in the clip's info (ClipInfo) now; the drawer keeps the precise tools
type Tab = 'trim' | 'effects';
const TABS: [Tab, MessageKey][] = [
  ['trim', 'editor.tab.trim'],
  ['effects', 'editor.tab.effects'],
];

/** saves still running per clip (an editor that was left): a reopened editor waits for them (never cuts twice) */
const INFLIGHT = new Map<string, Promise<Drafts | null>>();

/** the clip page's scroll positions per clip (this session): coming back to a video lands where she was */
const SCROLL = new Map<string, { l: number; r: number }>();
/** the clip page's right column (transcript, post) keeps at least this much width next to the player column */
const RIGHT_MIN = 340;

function fixedKey(id: string, clip: string) {
  return `ce.fixed.${id}/${clip}`;
}

function MissedCaptions({ doc, pause, edit, busy }: { doc: OutputDoc; pause: () => void; edit: EditFn; busy: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const missed = doc.warnings?.filter(w => w.code === 'caption-edit-missed') ?? [];
  const reviews = doc.captions.filter(c => !c.removed && c.review_text != null);
  if (!missed.length && !reviews.length) return null;
  const title = t(reviews.length ? 'te.checkCuts' : 'te.missedCaptions', { n: missed.length + reviews.length });
  return <>
    <button className="btn sm" title={title} aria-label={title} data-testid="caption-missed"
      onClick={() => { pause(); dialog.current?.showModal(); }}>
      <AlertTriangle className="ico" /><span>{title}</span>
    </button>
    <dialog className="caption-terms" aria-label={title} ref={dialog} onKeyDown={e => e.stopPropagation()}>
      <header>
        <h2>{title}</h2>
        <button className="btn ghost icon" aria-label={t('c.close')} onClick={() => dialog.current?.close()}><X className="ico" /></button>
      </header>
      {reviews.length > 0 && <>
        <p className="muted">{t('te.cutHint')}</p>
        <ol className="term-list">
          {reviews.map(c => <li key={JSON.stringify([c.id, c.text, c.review_text])}>
            <small>{fmtClock(c.start, true)}</small>
            <bdi>{c.text}</bdi>
            {c.review_text && <p>{t('te.keptSpeech')} <bdi>{c.review_text}</bdi></p>}
            <form onSubmit={async e => {
              e.preventDefault();
              const text = String(new FormData(e.currentTarget).get('caption') ?? '').trim();
              if (text && !busy && await edit([{ op: 'caption_text', cue: c.id, text, force: true }], true)
                  && reviews.length === 1 && !missed.length) dialog.current?.close();
            }}>
              <textarea className="inp" aria-label={t('te.checkText')} name="caption" defaultValue={c.text} rows={2} required />
              <button className="btn primary" disabled={busy}>{t('c.save')}</button>
            </form>
          </li>)}
        </ol>
      </>}
      {missed.length > 0 && <p className="muted">{t('te.missedHint')}</p>}
      <ol className="term-list">
        {missed.map(({ params: p }, i) => <li key={i} style={{ overflowWrap: 'anywhere' }}>
          {typeof p?.time === 'number' && <small>{t('te.oldTime', { time: fmtClock(p.time, true) })}</small>}
          <bdi>{p?.original}</bdi> → <bdi>{p?.correction}</bdi>
        </li>)}
      </ol>
    </dialog>
  </>;
}

/** `layout`: classic (the editor page) or studio (the Studio's one page per video, layout A of the 2026-10 review:
 * player with cover / captions / versions on the left, the question, the transcript and the post on the right, one AI
 * bar at the bottom). `ask`: the Studio row's open question about this clip (shown at the top of the page). */
/** ``more``: the Studio's ⋯ (the row's menu) at the end of the header; ``notice``: a line under it (an empty clip). */
export function OutputEditor({ id, clip, layout = 'classic', ask = null, place = null, more = null, notice = null }: { id: string; clip: string; layout?: 'classic' | 'studio'; ask?: InboxItem | null; place?: { project: string | null; pos: [number, number] | null } | null; more?: ReactNode; notice?: ReactNode }) {
  const studio = layout === 'studio';
  const { client, subscribe } = useEngine();
  const ui = useUi();
  const q = useRouteQuery();
  const inbox = useInbox();
  const [exportPrefer, setExportPrefer] = useState<string[] | null>(null);
  const hist = useHistory();
  const triage = useTriageState();
  const [doc, setDoc] = useState<ChatDoc | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>('trim');
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [sel, setSel] = useState<{ a: number; b: number } | null>(null);
  const [fxSel, setFxSel] = useState<string | null>(null);
  const [shotSel, setShotSel] = useState<number | null>(null);
  const [preview, setPreview] = useState<{ ops: EditOp[] | null; compare: boolean; before?: ChatDoc | null; rendered?: boolean }>({ ops: null, compare: false });
  const [drafts, setDrafts] = useState<{ turn: string; ops: EditOp[] }[]>([]);
  const [primary, setPrimary] = useState<Primary>('export');
  const [holdC, setHoldC] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [pickup, setPickup] = useState<Spot | null>(null);
  const pickupOn = useRef(false);
  pickupOn.current = !!pickup;
  const createOn = useCreateEnabled();
  useActiveTime(id, clip); // her active minutes on this clip, for Your numbers (kept on this Mac)
  const [delivery, setDelivery] = useState(false);
  const [sideBySide, setSideBySide] = useState(false);
  const [drawer, setDrawer] = useState(() => sessionStorage.getItem('ce.drawer') === '1');
  const [info, setInfo] = useState(() => localStorage.getItem('ce.info') !== '0');
  // the Studio page's AI: one bar at the bottom; what it says opens the conversation over the right column
  const alwaysReview = useAskAiEdits();
  const [reviewKey,setReviewKey] = useState('');
  const review = reviewKey === JSON.stringify([id,clip]);
  const setReview = (on:boolean) => setReviewKey(on ? JSON.stringify([id,clip]) : '');
  const [ai, setAi] = useState<{ open: boolean; all: boolean; text: string }>({ open: false, all: false, text: '' });
  const [effects, setEffects] = useState<EffectDef[]>([]);
  const [flash, setFlash] = useState<{ secs: number; n: number } | null>(null);
  // the pinned question's ticked cuts the clip does not have yet: skipped in the preview while she reviews
  const [pinCuts, setPinCuts] = useState<[number, number][]>([]);
  const [edl, setEdl] = useState<{ key: string; keep: [number, number][] } | null>(null);
  const [tsel, setTsel] = useState(false);
  const [find, setFind] = useState({ open: false, q: '', k: -1 });
  const [fixed, setFixed] = useState<Record<number, string>>(() => {
    try {
      return JSON.parse(localStorage.getItem(fixedKey(id, clip)) ?? '{}') as Record<number, string>;
    } catch {
      return {};
    }
  });
  const split = useSplit();
  // every other split of the page: the player column, the AI conversation's width, the editor's info above the chat
  const [bodyRef, body] = useBox<HTMLDivElement>();
  const [rightRef, rightBox] = useBox<HTMLDivElement>();
  const playerPane = usePane('studio.player', body.w ? body.w - 1 - RIGHT_MIN : undefined, body.w || undefined);
  const aiPane = usePane('studio.ai', body.w ? body.w - 160 : undefined);
  const infoPane = usePane('editor.info', rightBox.h ? rightBox.h - 220 : undefined);
  const leftCol = useRef<HTMLElement | null>(null);
  const rightCol = useRef<HTMLElement | null>(null);
  const cuts = useTextCuts(draftKey(id, clip));
  const pl = useRef<PlayerApi | null>(null);
  const chat = useRef<ChatApi | null>(null);
  const tp = useRef<TranscriptApi | null>(null);
  const stopAt = useRef<number | null>(null);
  const seekedFromQuery = useRef(false);
  const [n, setN] = useState(0);
  // An edit returns via HTTP and also emits output-edit. Coalesce the pair
  // before requesting a fresh transcript, timeline and export manifest.
  const refreshTimer = useRef<number | undefined>(undefined);
  const reload = useCallback(() => {
    if (refreshTimer.current !== undefined) return;
    refreshTimer.current = window.setTimeout(() => {
      refreshTimer.current = undefined;
      setN((x) => x + 1);
    }, 40);
  }, []);
  useEffect(() => () => {
    window.clearTimeout(refreshTimer.current);
    refreshTimer.current = undefined;
  }, [id, clip]);
  /** whose clip `doc` is (it stays on screen while the next clip loads) */
  const docKey = useRef('');

  useEffect(() => {
    if (!client) return;
    let alive = true;
    client
      .output(id, clip)
      .then((d) => alive && ((docKey.current = draftKey(id, clip)), setDoc(d as ChatDoc), setErr(null)))
      .catch((e) => alive && setErr(errText(e)));
    return () => {
      alive = false;
    };
  }, [client, id, clip, n]);
  useEffect(() => {
    if (!client) return;
    void client.effects().then((r) => {
      setEffectLabels(r.effects);
      setEffects(r.effects);
    });
  }, [client]);
  useEffect(() => subscribe((e) => (e.type === 'output-edit' && e.item === id && e.clip === clip ? reload() : undefined)), [subscribe, id, clip, reload]);
  useEffect(() => sessionStorage.setItem('ce.drawer', drawer ? '1' : '0'), [drawer]);
  useEffect(() => localStorage.setItem('ce.info', info ? '1' : '0'), [info]);
  useEffect(() => localStorage.setItem(fixedKey(id, clip), JSON.stringify(fixed)), [fixed, id, clip]);
  useEffect(() => {
    setSel(null);
    setFxSel(null);
    setFocusTarget(null);
    setSideBySide(false);
    setDelivery(false);
  }, [id, clip]);
  // arrived with ?t= (an inbox option, a calendar card, ⌘K): go there once the player is ready
  useEffect(() => {
    if (!doc || seekedFromQuery.current || q.t == null) return;
    seekedFromQuery.current = true;
    const at = Number(q.t);
    if (Number.isFinite(at)) window.setTimeout(() => pl.current?.seek(Math.max(0, at - 0.5)), 120);
  }, [doc, q.t]);

  const odoc = doc as unknown as OutputDoc | null;
  // the Studio page reads as words first (layout A): the transcript unless the clip has none. A clip without speech
  // (a music-only vlog, a photo story) opens on its timeline whatever tab was last used elsewhere, until she picks one
  const [tabPicked, setTabPicked] = useState(false);
  useEffect(() => setTabPicked(false), [clip]);
  const noWords = !!odoc && !odoc.words.length;
  const trimFilm = drawer && tab === 'trim' && (!studio || !ai.open) && noWords && odoc.caps.cut !== false;
  const dockTimeline = studio && trimFilm;
  const lowerTab: LowerTab = trimFilm || (noWords && !tabPicked) ? 'timeline' : (split.layout.tab ?? (odoc ? (studio && odoc.words.length ? 'transcript' : defaultTab(odoc)) : 'transcript'));
  const pickTab = useCallback((x: LowerTab) => (setDelivery(false), setDrawer(false), setTabPicked(true), split.setTab(x)), [split]);
  const words = useMemo(() => odoc?.words ?? [], [odoc]);
  const pending = hasDrafts(cuts.drafts);
  const dkey = useMemo(() => JSON.stringify(cuts.drafts), [cuts.drafts]);

  // ---------------------------------------------------------------- live skip preview of the pending cuts
  useEffect(() => {
    if (!client || !odoc || !pending) {
      setEdl(null);
      return;
    }
    const ac = new AbortController();
    const tm = window.setTimeout(() => {
      client
        .previewEdl(id, clip, draftOps(odoc.words, cuts.drafts, odoc.words_sig), ac.signal)
        .then((r) => setEdl({ key: dkey, keep: r.keep }))
        .catch(() => undefined);
    }, 100);
    return () => {
      window.clearTimeout(tm);
      ac.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, id, clip, dkey, odoc?.words_sig, odoc?.cuts]);
  const spans = useMemo(() => (odoc ? draftSpans(odoc.words, cuts.drafts) : []), [odoc, cuts.drafts]);
  const appliedKeep = useMemo(() => (odoc ? segments(odoc.duration, odoc.cuts, odoc.trim) : []), [odoc]);
  const keep = useMemo(() => {
    if (!odoc) return [];
    if (!pending) return appliedKeep;
    if (edl?.key === dkey) return edl.keep;
    return segments(odoc.duration, [...odoc.cuts, ...spans.map(([a, b]) => ({ start: a, end: b }))], odoc.trim);
  }, [odoc, pending, appliedKeep, edl, dkey, spans]);
  const speed = odoc?.speed || 1;
  const durNow = keptSeconds(appliedKeep) / speed;
  const durAfter = keptSeconds(keep) / speed;

  const edit = useCallback(
    async (ops: EditOp[], undoToast = false) => {
      if (!client) return false;
      setBusy('edit');
      try {
        const r = await client.editOutput(id, clip, ops);
        reload();
        const w = r.warnings?.[0];
        if (w) ui.toast(emsg(w));
        else if (undoToast)
          ui.toast(r.step?.describe?.map(emsg).join(' · ') || t('editor.saved'), {
            undo: async () => {
              await client.undoOutput(id, clip);
              reload();
            },
          });
        return true;
      } catch (e) {
        ui.toast(errText(e), { error: true });
        return false;
      } finally {
        setBusy(null);
      }
    },
    [client, id, clip, reload, ui],
  );
  // the version playing (the Versions switcher, the player's own size chips, ?v= in the link)
  const [ver, setVer] = useState<string | undefined>(q.v);
  useEffect(() => setVer(q.v), [clip, q.v]);
  // a goal video made in several languages: its siblings' versions play here too (another language's file, as is)
  const langs = useLangVersions(id);
  const [other, setOther] = useState<OtherPick | null>(null);
  useEffect(() => setOther(null), [id, clip]);
  const playMine = useCallback((a: string) => (setOther(null), setVer(a)), []);
  // a cover picked: the player shows it at once (paused at its start, the poster), before the edit is saved
  const [coverPick, setCoverPick] = useState<{ t: number; text?: string | null; style?: string | null } | null>(null);
  useEffect(() => setCoverPick(null), [clip]);
  // ... until the clip's doc has it
  const savedCoverT = (doc as unknown as OutputDoc | null)?.cover_edit?.t;
  useEffect(() => {
    if (coverPick && savedCoverT != null && Math.abs(savedCoverT - coverPick.t) < 0.01) setCoverPick(null);
  }, [coverPick, savedCoverT]);
  const editV = useCallback(
    (ops: EditOp[], undoToast = false) => {
      const c = ops.find((o) => o.op === 'cover') as { t?: number; text?: string; style?: string } | undefined;
      if (c && typeof c.t === 'number') {
        setCoverPick({ t: c.t, text: c.text, style: c.style });
        pl.current?.pause();
        pl.current?.seek(0);
      }
      return edit(ops, undoToast).then((ok) => (!ok && c && setCoverPick(null), ok));
    },
    [edit],
  );
  const undo = useCallback(
    async (steps = 1, redo = false) => {
      if (!client) return;
      try {
        await (redo ? client.redoOutput(id, clip, steps) : client.undoOutput(id, clip, steps));
        setSave((x) => (x.kind === 'saved' ? { kind: 'idle' } : x)); // "Cut saved · Undo" is about the step just undone / redone
        reload();
      } catch (e) {
        ui.toast(errText(e), { error: true });
      }
    },
    [client, id, clip, reload, ui],
  );

  // ---------------------------------------------------------------- deletes save by themselves (ux/fewer-steps)
  // A burst of deletes = one engine step + one cut card in the chat, saved COMMIT_DELAY_MS after the last one, one save
  // at a time; the preview skips the words from the first moment. Leaving the clip, ⌘↵ and Export save at once.
  const dk = draftKey(id, clip);
  const draftsRef = useRef<{ key: string; d: Drafts }>({ key: dk, d: cuts.drafts });
  draftsRef.current = { key: dk, d: cuts.drafts };
  const docRef = useRef<{ key: string; doc: OutputDoc | null }>({ key: dk, doc: null });
  if (odoc && docKey.current === dk) docRef.current = { key: dk, doc: odoc };
  const mounted = useRef(true);
  const [save, setSave] = useState<CutSave>({ kind: 'idle' });
  const committedRef = useRef(cuts.committed);
  committedRef.current = cuts.committed;
  const saveCut = useCallback(
    (k: string, item: string, c: string) =>
      async (v: Drafts): Promise<boolean> => {
        if (!client) return false;
        // the same clip reopened while the last editor's save still runs: wait for it, never send those words twice
        const prev = INFLIGHT.get(k);
        if (prev) {
          const done = await prev;
          if (done) {
            v = subtractDrafts(v, done);
            if (draftsRef.current.key === k) draftsRef.current = { key: k, d: subtractDrafts(draftsRef.current.d, done) };
            committedRef.current(done);
          }
          if (!hasDrafts(v)) return true;
        }
        let ok: (d: Drafts | null) => void = () => undefined;
        INFLIGHT.set(k, new Promise((r) => (ok = r)));
        try {
          const d = docRef.current.key === k && docRef.current.doc ? docRef.current.doc : ((await client.output(item, c)) as unknown as OutputDoc);
          const ops = draftOps(d.words, v, d.words_sig);
          const sp = d.speed || 1;
          const kept0 = keptSeconds(segments(d.duration, d.cuts, d.trim)) / sp;
          const kept1 = keptSeconds(segments(d.duration, [...d.cuts, ...draftSpans(d.words, v).map(([a, b]) => ({ start: a, end: b }))], d.trim)) / sp;
          const secs = Math.round(Math.max(0, kept0 - kept1) * 10) / 10;
          const done = () => {
            if (mounted.current && draftsRef.current.key === k) {
              draftsRef.current = { key: k, d: subtractDrafts(draftsRef.current.d, v) };
              committedRef.current(v);
            } else storeCommitted(k, v);
          };
          if (!ops.length) {
            done();
            ok(v);
            return true;
          }
          if (mounted.current) setSave({ kind: 'saving', secs });
          const r = await client.editOutput(item, c, ops, null, { by: 'you', note: 'transcript' });
          const runs = wordRuns(v);
          const said = runs.map(([a, b]) => joinWords(d.words, a, b)).join(' / ');
          if (r.step?.id)
            await client
              .addChatTurn(item, c, { role: 'user', card: 'transcript', status: 'applied', applied_step: r.step.id, applied_ops: ops.length, text: said.slice(0, 1800), reply: JSON.stringify({ before: Math.round(kept0 * 10) / 10, after: Math.round(kept1 * 10) / 10, phrases: runs.length, pauses: ops.length - runs.length, secs }) })
              .catch(() => undefined);
          // the clip with the cut first, then the drafts go: the preview never plays the words for a moment
          if (mounted.current && docRef.current.key === k) {
            const fresh = await client.output(item, c).catch(() => null);
            if (fresh && mounted.current && docRef.current.key === k) setDoc(fresh as ChatDoc);
          }
          done();
          ok(v);
          if (mounted.current && docRef.current.key === k) {
            setSave({ kind: 'saved', secs, step: r.step?.id ?? null });
            const w = r.warnings?.find((x) => x.code !== 'source-changed');
            if (w) ui.toast(emsg(w));
          }
          return true;
        } catch (e) {
          ok(null);
          if (e instanceof EngineError && e.code === 'stale-words') {
            // the words changed under the drafts (re-transcribed): they cannot be placed any more
            if (mounted.current && draftsRef.current.key === k) cuts.clear();
            else storeCommitted(k, v);
            reload();
          }
          if (mounted.current && docRef.current.key === k) setSave({ kind: 'error', why: errText(e) });
          return false;
        } finally {
          if (INFLIGHT.get(k)) INFLIGHT.delete(k);
        }
      },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [client],
  );
  const committer = useMemo(
    () =>
      new AutoCommit<Drafts>({
        get: () => (draftsRef.current.key === dk ? draftsRef.current.d : loadDrafts(dk).cur),
        empty: (v) => !hasDrafts(v),
        key: draftsKey,
        delay: COMMIT_DELAY_MS,
        // less than a second would be left: nothing is saved (the status says so, Undo brings the words back)
        ready: (v) => {
          const d = docRef.current.key === dk ? docRef.current.doc : null;
          if (!d) return true;
          const left = keptSeconds(segments(d.duration, [...d.cuts, ...draftSpans(d.words, v).map(([a, b]) => ({ start: a, end: b }))], d.trim));
          return left >= 1;
        },
        commit: saveCut(dk, id, clip),
      }),
    [dk, id, clip, saveCut],
  );
  useEffect(
    () => () => {
      // leaving the clip (or the editor): what is not saved yet is saved now, in the background
      void committer.flush();
    },
    [committer],
  );
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const draftSig = useMemo(() => draftsKey(cuts.drafts), [cuts.drafts]);
  useEffect(() => {
    if (!odoc) return;
    if (pending && durAfter < 1) {
      setSave({ kind: 'short' });
      return;
    }
    if (pending) setSave((x) => (x.kind === 'error' || x.kind === 'saving' ? x : { kind: 'saving', secs: Math.max(0, durNow - durAfter) }));
    else setSave((x) => (x.kind === 'short' || (x.kind === 'saving' && !committer.busy) ? { kind: 'idle' } : x));
    committer.changed();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draftSig, committer, !!odoc]);
  // "Saved" fades after a few seconds (⌘Z still undoes)
  useEffect(() => {
    if (save.kind !== 'saved') return;
    const tm = window.setTimeout(() => setSave((x) => (x === save ? { kind: 'idle' } : x)), 5000);
    return () => window.clearTimeout(tm);
  }, [save]);
  const flushCuts = useCallback(() => committer.flush(), [committer]);
  // every saved change re-renders the clip in the background (what goes out is what she sees)
  const auto = useAutoRender(id, clip, odoc, flushCuts);
  const sched = useClipSchedule(id, clip, odoc?.targets);
  const [picking, setPicking] = useState(false);
  // the rendered "after" of a look: render the clip as it is now (once; an unchanged clip is a cache hit)
  const wantsRender = !holdC && preview.compare && !!preview.before && !!preview.rendered && !!doc && !doc.renders.some((r) => r.fresh);
  const renderRef = useRef<() => void>(() => undefined);
  useEffect(() => {
    if (wantsRender && busy !== 'render') renderRef.current();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wantsRender]);
  const undoSaved = useCallback(async () => {
    if (save.kind === 'short') return cuts.undo();
    if (save.kind !== 'saved' || !client || !save.step) return;
    setSave({ kind: 'idle' });
    try {
      const last = doc?.steps[doc.steps.length - 1];
      if (last?.id === save.step) await client.undoOutput(id, clip, 1);
      else await client.revertOutput(id, clip, save.step);
      reload();
    } catch (e) {
      ui.toast(errText(e), { error: true });
    }
  }, [save, client, doc, id, clip, cuts, reload, ui]);
  const restoreCut = useCallback(
    async (index: number) => {
      if (!client) return;
      try {
        await client.editOutput(id, clip, [{ op: 'cut_remove', index }], null, { by: 'you', note: 'transcript' });
        reload();
      } catch (e) {
        ui.toast(errText(e), { error: true });
      }
    },
    [client, id, clip, reload, ui],
  );
  /** Bring back the recording's automatic cuts of one kind (one step, with Undo). */
  const restoreAuto = useCallback(
    async (indexes: number[]) => {
      if (!client || !indexes.length) return false;
      try {
        await client.editOutput(id, clip, restoreOps(indexes), null, { by: 'you', note: 'transcript' });
        reload();
        ui.toast(t('pk.auto.restored', { n: indexes.length }), {
          undo: async () => {
            await client.undoOutput(id, clip);
            reload();
          },
        });
        return true;
      } catch (e) {
        ui.toast(errText(e), { error: true });
        return false;
      }
    },
    [client, id, clip, reload, ui],
  );
  /** Record a pickup at the selected words: the pending transcript cuts are saved first (the spot is in words). */
  const startPickup = useCallback(
    async (s: { a: number; b: number }, kind: Spot['kind']) => {
      const d = docRef.current.doc;
      if (!d || !d.words.length) return;
      if (hasDrafts(draftsRef.current.d) && !(await committer.flush())) return;
      pl.current?.pause();
      setPickup(spotOf(d.words, s, kind));
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  const shareSelection = useMemo(() => [clip], [clip]);
  const [lastFix, setLastFix] = useState<{item: string; clip: string; from: string; to: string}>();
  const fixWord = useCallback(
    async (i: number, text: string) => {
      if (!odoc) return false;
      const w = odoc.words[i];
      const mid = (w.t + w.te) / 2;
      const cue = odoc.captions.find((c) => !c.removed && !c.added && mid >= c.start - 0.05 && mid <= c.end + 0.05);
      const next = cue ? fixInCue(cue.text, fixed[i] ?? w.w, text) : null;
      if (!cue || next == null) {
        ui.toast(t('te.fixNoCue'), { error: true });
        return false;
      }
      const ok = await edit([{ op: 'caption_text', cue: cue.id, text: next, force: true } as unknown as EditOp], true);
      if (ok) {
        setLastFix({item: id, clip, from: fixed[i] ?? w.w, to: text});
        setFixed((f) => ({ ...f, [i]: text }));
      }
      return ok;
    },
    [odoc, fixed, edit, ui, clip, id],
  );

  // ---------------------------------------------------------------- find (⌘F)
  const { hits, starts: hitStarts, canCut } = useMemo(
    () => findTranscript(words, fixed, odoc?.cuts ?? [], find.open ? find.q : ''),
    [find.open, find.q, words, fixed, odoc?.cuts],
  );

  // keys (§5.10 + text-edit §3): ⌘1/2/3 layout, ⌘\ chat, ⌘E transcript / timeline, ⌘F find, ⌘↵ apply, ⌘Z / ⇧⌘Z,
  // hold C original, E precise edit (fix text while words are selected), / the chat, Esc
  const keysRef = useRef<(e: KeyboardEvent) => void>(() => undefined);
  keysRef.current = (e: KeyboardEvent) => {
    if (e.target instanceof Element && e.target.closest('dialog[open]')) return;
    if (pickupOn.current) return; // the pickup recorder has the keys (Space, Esc)
    const mod = e.metaKey || e.ctrlKey;
    const k = e.key.toLowerCase();
    if (mod && !e.shiftKey && !e.altKey && ['1', '2', '3'].includes(e.key)) {
      if (studio) return; // the Studio's ⌘1–9 pick a video
      e.preventDefault();
      e.stopImmediatePropagation(); // not the app's ⌘1-⌘4 navigation while editing
      split.setPreset((['watch', 'balanced', 'edit'] as const)[Number(e.key) - 1]);
      return;
    }
    if (mod && e.key === '\\') {
      e.preventDefault();
      if (studio) setAi((a) => ({ ...a, open: !a.open }));
      else split.toggleChat();
      return;
    }
    if (mod && k === 'e' && !e.shiftKey) {
      e.preventDefault();
      pickTab(lowerTab === 'transcript' ? 'timeline' : 'transcript');
      return;
    }
    if (mod && k === 'f' && lowerTab === 'transcript' && words.length) {
      e.preventDefault();
      setFind((f) => ({ ...f, open: true }));
      return;
    }
    if (mod && e.key === 'Enter') {
      e.preventDefault();
      if (pending) void flushCuts();
      else chat.current?.applyLatest();
      return;
    }
    if (document.querySelector('.scrim, .ctx, .flow-screen-film')) return;
    if (isTyping(e.target)) return;
    if (mod && k === 'z') {
      e.preventDefault();
      resetAudition();
      if (e.shiftKey && cuts.canRedo) cuts.redo();
      else if (!e.shiftKey && cuts.canUndo && pending) cuts.undo();
      else void undo(1, e.shiftKey);
    } else if (!mod && e.key === '/') {
      e.preventDefault();
      if (studio) {
        setAi((a) => ({ ...a, open: true, all: false }));
        window.setTimeout(() => chat.current?.focus('/'), 30);
        return;
      }
      split.openChat();
      chat.current?.focus('/');
    } else if (!mod && !e.altKey && k === 'e') {
      if (tsel) return; // the transcript's fix-text
      setAi(a => ({ ...a, open: false }));
      setDrawer((d) => !d);
    } else if (!mod && !e.altKey && k === 'c' && !e.repeat) {
      setHoldC(true);
    } else if (e.key === 'Escape') {
      if (tsel) return;
      if (chat.current?.escape()) return;
      if (drawer) setDrawer(false);
      else {
        setSel(null);
        pl.current?.setSelection(null);
        setFxSel(null);
      }
    }
  };
  useEffect(() => {
    const down = (e: KeyboardEvent) => keysRef.current(e);
    const up = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === 'c') setHoldC(false);
    };
    window.addEventListener('keydown', down, true);
    window.addEventListener('keyup', up);
    return () => {
      window.removeEventListener('keydown', down, true);
      window.removeEventListener('keyup', up);
    };
  }, []);

  const render = async (quality: 'preview' | 'final' = 'preview', targets = 'primary') => {
    if (!client) return;
    setBusy('render');
    if (!(await flushCuts())) return setBusy(null); // the transcript's cuts belong in this render
    try {
      await client.renderOutput(id, clip, { quality, targets });
      reload();
    } catch (e) {
      ui.toast(errText(e), { error: true });
    } finally {
      setBusy(null);
    }
  };
  renderRef.current = () => void render('preview');
  const playRange = useCallback((a: number, b: number) => {
    pl.current?.seek(a);
    stopAt.current = b;
    pl.current?.play();
  }, []);
  const onTime = useCallback((x: number) => {
    setTime(x);
    if (stopAt.current != null && x >= stopAt.current) {
      stopAt.current = null;
      pl.current?.pause();
    }
  }, []);
  const onSkip = useCallback((secs: number) => setFlash((f) => ({ secs, n: (f?.n ?? 0) + 1 })), []);
  useEffect(() => {
    if (!flash) return;
    const tm = window.setTimeout(() => setFlash(null), 1200);
    return () => window.clearTimeout(tm);
  }, [flash]);
  const { strip, failed: stripFailed } = useStrip(client, id, clip, doc?.files[0]?.path ?? null);
  const clipShots = useClipShots(id, doc ? clip : null);
  const transcribe = useTranscribe(client, subscribe, id, clip, reload);
  const onPreview = useCallback((v: { ops: EditOp[] | null; compare: boolean; before?: ChatDoc | null; rendered?: boolean }) => setPreview(v), []);
  // Listen across the join on the source clock after the new skip ranges are in the player.
  const [audition, setAudition] = useState<{ key: string; a: number; b: number } | null>(null);
  const auditionNext = useRef(false);
  useEffect(() => {
    stopAt.current = null;
    setAudition(null);
    auditionNext.current = false;
  }, [dk]);
  const resetAudition = () => {
    if (stopAt.current != null) pl.current?.pause();
    stopAt.current = null;
    auditionNext.current = false;
    setAudition(null);
  };
  const setTextDrafts = useCallback((f: (d: Drafts) => Drafts) => {
    const next = f(cuts.drafts);
    if (studio && odoc && !other) {
      const changed = draftSpans(odoc.words, next).find(([a,b]) => !spans.some(([x,y]) => x === a && y === b));
      auditionNext.current = !!changed;
      setAudition(changed ? { key: dk, a: Math.max(odoc.trim?.start ?? 0, changed[0] - 1.25),
        b: Math.min(odoc.trim?.end ?? odoc.duration, changed[1] + 1.5) } : null);
    }
    cuts.set(() => next);
  }, [cuts, dk, odoc, other, spans, studio]);
  useEffect(() => {
    if (!auditionNext.current || audition?.key !== dk || !pending) return;
    auditionNext.current = false;
    playRange(audition.a, audition.b);
  }, [audition, dk, pending, playRange]);
  const trialHost = useRef<HTMLDivElement>(null);
  const [focusTarget, setFocusTarget] = useState<{ pick: (x: number, y: number) => void } | null>(null);
  useEffect(() => {
    if (!drawer || tab !== 'effects' || ai.open || other) setFocusTarget(null);
  }, [drawer, tab, ai.open, other]);
  const focusActive = !!focusTarget && drawer && tab === 'effects' && !ai.open && !other;
  const jumpWord = useCallback(
    (i: number) => {
      const w = odoc?.words[i];
      if (!w) return;
      pl.current?.seek(w.t);
      tp.current?.reveal(i);
    },
    [odoc],
  );

  // Before / after of an applied AI change: the clip as it was. Same timeline -> the split wipe over the overlays;
  // cuts / trim / speed changed -> the player plays the before version (badge "Before") until it is toggled off
  // a look the live player cannot draw (skin smoothing, a grade, sound): "after" is the clip rendered once, played
  // against the live view (which is the before of that look)
  const renderedCmp = !holdC && preview.compare && !!preview.before && !!preview.rendered;
  const before = !holdC && preview.compare && preview.before && !preview.rendered ? (preview.before as unknown as OutputDoc) : null;
  const sameTimeline = !!before && !!odoc && JSON.stringify([before.cuts, before.trim ?? null, before.speed]) === JSON.stringify([odoc.cuts, odoc.trim ?? null, odoc.speed]);
  const view = useMemo(() => (odoc ? (before && !sameTimeline ? previewDoc(before, null) : previewDoc(odoc, holdC || before ? null : preview.ops)) : null), [odoc, preview.ops, holdC, before, sameTimeline]);
  // the transcript's own suggestions in the chat: fillers become pending cuts (no model), unsure words to check
  const textSugs = useMemo(() => {
    if (!odoc?.marks?.length) return [];
    const out: { id: string; icon: typeof Scissors; title: string; sub: string; run: () => void }[] = [];
    const cutAt = (i: number) => odoc.cuts.some((c) => (odoc.words[i].t + odoc.words[i].te) / 2 >= c.start && (odoc.words[i].t + odoc.words[i].te) / 2 <= c.end);
    const fill = odoc.marks.filter((m) => m.kind === 'filler' && !cutAt(m.i0));
    if (fill.length) {
      const groups = new Map<string, { text: string; n: number }>();
      for (const m of fill) groups.set(m.group, { text: m.text, n: (groups.get(m.group)?.n ?? 0) + 1 });
      const secs = fill.reduce((a, m) => a + m.save_s, 0);
      out.push({
        id: 'fillers',
        icon: Scissors,
        title: t('te.sug.fillers', { n: fill.length }),
        sub: [...[...groups.values()].sort((a, b) => b.n - a.n).map((g) => `${g.text} ×${g.n}`), `−${secs.toFixed(1)} s`].join(' · '),
        run: () => {
          pickTab('transcript');
          cuts.set((d) => ({ words: { ...d.words, ...Object.fromEntries(fill.flatMap((m) => Array.from({ length: m.i1 - m.i0 + 1 }, (_, k) => [m.i0 + k, d.words[m.i0 + k] ?? 'filler']))) }, gaps: d.gaps }));
        },
      });
    }
    const unsure = odoc.marks.filter((m) => m.kind === 'lowconf' && !cutAt(m.i0));
    if (unsure.length)
      out.push({
        id: 'unsure',
        icon: Type,
        title: t('te.sug.unsure', { n: unsure.length }),
        sub: unsure.slice(0, 3).map((m) => m.text).join(' · '),
        run: () => {
          pickTab('transcript');
          window.setTimeout(() => jumpWord(unsure[0].i0), 60);
        },
      });
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [odoc]);
  const marks = useMemo(() => (odoc ? markers(odoc, drafts) : []), [odoc, drafts]);
  // the Studio page: back on a video, its columns scroll to where she left them
  const hasDoc = !!doc;
  useLayoutEffect(() => {
    if (!studio || !hasDoc) return;
    const k = `${id}/${clip}`;
    const l = leftCol.current;
    const r = rightCol.current;
    const at = SCROLL.get(k);
    if (at && l) l.scrollTop = at.l;
    if (at && r) r.scrollTop = at.r;
    const on = () => SCROLL.set(k, { l: l?.scrollTop ?? 0, r: r?.scrollTop ?? 0 });
    l?.addEventListener('scroll', on, { passive: true });
    r?.addEventListener('scroll', on, { passive: true });
    return () => {
      l?.removeEventListener('scroll', on);
      r?.removeEventListener('scroll', on);
    };
  }, [studio, hasDoc, id, clip]);
  const project = hist.data?.items.find((x) => x.id === id);
  // nothing is said in it: silent footage, or a vlog / photo story with no words (music only)
  const noSpeech = !!doc && !doc.words.length && (strip?.has_audio === false || ['vlog', 'photo-story'].includes(project?.recipe ?? ''));
  const pinItem = (q.item ? inbox.all.find((x) => x.key === q.item) : null) ?? (studio ? ask : null)
    ?? asksFor(inbox.all, id, clip)[0] ?? asksFor(inbox.all, id, null)[0];
  const triageItem = triage ? inbox.items.find((x) => x.key === triage.keys[triage.i]) ?? null : null;
  const fresh = doc?.renders.filter((r) => r.fresh) ?? [];
  // Film selections and I/O refer to the original frames, even after a shorter render completes.
  const retimed = !!doc && transcriptNeedsSource(doc);
  const sourceTrim = trimFilm && retimed;
  const renderedAfter = renderedCmp && !sourceTrim && fresh.length > 0;
  // Transcript-only edits need source timestamps after retiming. A narration or sound edit keeps the original
  // timing, so its fresh render must remain audible even after comparison closes or the clip is reopened.
  const sourceTimes = sourceTrim || (lowerTab === 'transcript' && retimed) || pending || pinCuts.length > 0 || (!!before && !sameTimeline);
  const useFresh = !holdC && fresh.length > 0 && (!sourceTimes || renderedAfter);
  // A range marked on a shortened render cannot be used as source times (or vice versa).
  const editedClock = noWords && retimed && useFresh;
  useLayoutEffect(() => {
    setSel(null);
    pl.current?.setSelection(null);
  }, [editedClock]);

  if (err && !doc && studio)
    return (
      <div className="cs cs-state" data-testid="editor-error">
        <Empty title={t('st.pageFailed')} hint={err} action={<button className="btn" onClick={() => (setErr(null), reload())} data-testid="editor-retry">{t('c.retry')}</button>} />
      </div>
    );
  if (err && !doc)
    return (
      <div className="pg">
        <a className="back" href={projectHref(id)}>
          <ArrowLeft className="ico" />
          {t('c.back')}
        </a>
        <Empty title={err} />
      </div>
    );
  if ((!doc || !view || !odoc) && studio)
    return (
      <div className="cs" aria-busy="true" aria-label={t('c.loading')} data-testid="editor-loading">
        <header className="cs-top">
          <div className="cs-title">
            <Sk h={12} w={120} />
            <Sk h={22} w={320} />
          </div>
        </header>
        <div className="cs-body" style={{ ['--cs-player' as string]: `${playerPane.size}px` }}>
          <section className="cs-left">
            <div className="ce-stage">
              <div className="sk" style={{ aspectRatio: '3 / 4', maxHeight: '46vh', margin: '0 auto', borderRadius: 10 }} />
            </div>
          </section>
          <span className="splitter col" aria-hidden />
          <section className="cs-right" style={{ padding: 'var(--s2) var(--s3)', gap: 12 }}>
            <Sk h={28} w={220} />
            <Sk h={16} />
            <Sk h={16} w="80%" />
            <Sk h={16} w="60%" />
          </section>
        </div>
        <footer className="cs-ai">
          <Sk h={36} />
        </footer>
      </div>
    );
  if (!doc || !view || !odoc)
    return (
      <div className="ce" aria-busy="true" style={{ ['--ce-chat' as string]: `${split.layout.chatW}px` }}>
        <div className="ce-top">
          <Sk h={20} w={260} />
        </div>
        <div className="ce-main">
          <div className="ce-stage">
            <div className="sk" style={{ flex: 1, minHeight: 300, borderRadius: 10 }} />
          </div>
          <div className="ce-tl">
            <Sk h={90} />
          </div>
        </div>
        <span />
        <aside className="cc">
          <div className="cc-log">
            <Sk h={14} w="70%" />
            <Sk h={52} />
            <Sk h={52} />
          </div>
        </aside>
      </div>
    );

  const files: ClipFile[] = useFresh ? editedFiles(doc.renders, doc.files) : doc.files;
  // paused at its start the player shows the cover: the one she just picked (its frame and title), the render's own
  // once the clip is rendered with it, else the clip's cover - never a black first frame
  const coverEdit = odoc?.cover_edit;
  const freshCover = doc.renders.find((r) => r.target === 'primary' && r.quality === 'final' && r.fresh && r.cover);
  const playingFile = files.find((f) => f.aspect === ver) ?? files[0];
  // Only pair files from the same generation. A retimed output and its
  // unedited source can have similar lengths but refer to different frames.
  const isRender = (file: ClipFile) => fresh.some(r => r.file === file.path);
  const pair = studio && !other && !pending && !before && !preview.ops && playingFile
    ? files.find(f => f.aspect === ({ '9:16': '16:9', '16:9': '9:16' } as Record<string, string>)[playingFile.aspect]
      && isRender(f) === isRender(playingFile) && f.path !== playingFile.path)
    : undefined;
  async function reviewCut() {
    const selected = pl.current?.file() ?? playingFile;
    if (!client || !selected || !doc || busy) return;
    const from = location.hash;
    pl.current?.pause();
    const at = pl.current?.time() ?? 0;
    setBusy('review');
    try {
      if (!(await flushCuts()) || !mounted.current || location.hash !== from) return;
      const rendered = fresh.find((r) => r.file === selected.path);
      const target = rendered?.target ?? 'primary';
      const original = selected.path === doc.files[0]?.path;
      let path = selected.path;
      if ((rendered && rendered.quality !== 'final') || (!rendered && original && (doc.steps.length || pending))) {
        const result = await client.renderOutput(id, clip, { quality: 'final', targets: target });
        const final = result.targets.find((r) => r.target === target);
        if (!final) throw new Error(t('st.pageFailed'));
        path = final.file;
      }
      if (!mounted.current || location.hash !== from) return;
      const data = await client.reviewOutput(id, clip, path);
      const batch = data.batches.find((b) => b.id === data.nextBatch);
      if (!batch || !mounted.current || location.hash !== from) return;
      const row = batch.rows[0];
      const position = !rendered && original ? keptTime(keep, at, speed) : at;
      if (row.versions.length === 1 && position > 0) {
        sessionStorage.setItem('sr-view-' + row.id + '-0-0', String(position));
      }
      localStorage.setItem('review-batch', batch.id);
      localStorage.setItem('review-row', row.id);
      go({ name: 'source-review' });
    } catch (e) {
      ui.toast(errText(e), { error: true });
    } finally {
      if (mounted.current) setBusy(null);
    }
  }
  const onPrimary = !playingFile || playingFile.aspect === files[0]?.aspect;
  const coverPickNow = coverPick ?? (coverEdit?.t != null ? { t: coverEdit.t, text: coverEdit.text ?? odoc?.title, style: coverEdit.style } : null);
  const poster = onPrimary
    ? posterLook({
        pick: coverPickNow,
        rendered: coverPick ? null : (freshCover?.cover ?? null),
        renderedV: freshCover?.key ?? freshCover?.at,
        cover: odoc?.cover ?? null,
        coverV: odoc?.cover_v,
        file: doc.files[0]?.path ?? null,
        duration: doc.duration,
      })
    : // another version: its own cover beside its file (that size's), else its frame
      posterLook({ pick: null, rendered: playingFile.path.replace(/\.mp4$/i, '.cover.jpg'), renderedV: playingFile.v, cover: null, file: playingFile.path, duration: playingFile.duration ?? doc.duration });
  // the platforms this clip goes to: scheduled, else the ones picked to schedule
  // a recorded take not finished yet: Finish is its one filled button (it becomes the video), Schedule after it
  const finishing = !!doc.recording && !doc.recording.finished;
  const postPfs = sched.g ? sched.g.posts.filter((x) => x.enabled !== false).map((x) => x.platform.split(':')[0]) : sched.pfs;
  // the export card ticks the platforms of the version she exports from, else where she posts the clip
  const openExport = (pfs?: string[]) => (setExportPrefer(pfs?.length ? pfs : postPfs.length ? postPfs : null), setAi((a) => ({ ...a, open: true, all: false })), void flushCuts().then(ok => { if (ok) chat.current?.openCard('export'); }));
  // the original plays with the edit applied (not its fresh render): the player says the edit's length, not the file's
  const edLength = !useFresh && !other && Math.abs(durNow - doc.duration) > 0.05 ? durNow : null;
  const playerCuts = useFresh
    ? []
    : [...view.cuts, ...(pending ? keepToCuts(keep, doc.duration).filter((c) => !view.cuts.some((v) => Math.abs(v.start - c.start) < 0.01 && Math.abs(v.end - c.end) < 0.01)) : []), ...pinCuts.map(([a, b]) => ({ start: a, end: b }))];
  const firstWord = doc.words.find((w) => w.w.length >= 2)?.w;
  const aspect = doc.files[0]?.aspect;
  const labels = [t('ce.before'), t('ce.after')] as [string, string];
  const compare = before ? (sameTimeline ? { effects: before.effects, captions: before.captions, labels } : null) : preview.compare && !holdC && preview.ops ? { effects: odoc.effects, labels } : null;
  const canFix = !!doc.caps.caption_text && doc.captions.some((c) => !c.added);
  const cutNote = doc.mode === 'flattened' && doc.caps.cut_strategy === 'snap_captions' ? t('te.note.snap') : null;
  const stageRows = `minmax(0, ${split.stage}fr) 1px minmax(${MIN_LOWER}px, ${1 - split.stage}fr)`;
  // the player's share of the editor's height, as a pane: min / max from the min sizes, steps of 4 %
  const stageSpec = split.height > MIN_STAGE + MIN_LOWER ? { def: PRESETS.balanced, min: MIN_STAGE / split.height, max: 1 - MIN_LOWER / split.height } : { def: PRESETS.balanced, min: 0.15, max: 0.85 };

  const otherPf = other?.file.platform ? other.file.platform.split(':')[0] : null;
  const otherPoster = other
    ? posterLook({
        pick: null,
        rendered: other.file.path === other.v.clip.files[0]?.path && other.v.clip.cover ? other.v.clip.cover : other.file.path.replace(/\.mp4$/i, '.cover.jpg'),
        renderedV: other.file.path === other.v.clip.files[0]?.path ? other.v.clip.cover_v : other.file.v,
        cover: null,
        file: other.file.path,
        duration: other.file.duration ?? other.v.clip.duration ?? 0,
      })
    : null;
  const reviewButton = !other && playingFile && !finishing && (
    <button className="btn sm" data-testid="flow-review-cut" title={t('sr.reviewCutHint')}
      disabled={!!busy || !!preview.ops || !!before || !!drafts.length || holdC || !!pinCuts.length}
      onClick={() => void reviewCut()}>
      <Scissors className="ico" />{t(busy === 'review' ? 'sr.preparing' : 'sr.reviewCut')}
    </button>
  );
  const stageEl = (
    <section className="ce-stage">
      {!other && playingFile && <ReviewMarks key={JSON.stringify([id,clip,playingFile.path,playingFile.v])} item={id}
        variant={JSON.stringify([clip,playingFile.path,playingFile.v])} playing={playing} player={pl} />}
      {other ? (
        // another language's version: its own file as it goes out (its captions, cover, watermark burned in)
        <Player
          key={`other:${other.file.path}`}
          files={[{ ...other.file, label: undefined }]}
          duration={other.file.duration ?? other.v.clip.duration ?? undefined}
          badge={[langName(other.v.lang), otherPf ? pfName(otherPf) : null, other.file.aspect].filter(Boolean).join(' · ')}
          poster={otherPoster ? <CoverPoster look={otherPoster} /> : null}
          testId="editor-player"
        />
      ) : (
      <Player
        ref={pl}
        key={files.map((f) => f.path).join('|')}
        files={files}
        initialAspect={ver}
        companion={sideBySide && !focusActive ? pair : undefined}
        onPoint={focusActive ? (x,y) => { focusTarget.pick(x,y); setFocusTarget(null); } : undefined}
        tools={doc.files[0] && doc.caps.effects !== false && effects.some(x => x.id === 'privacy-sticker') ?
          <FacePick key={doc.files[0].path} source={doc.files[0]} pause={()=>pl.current?.pause()} time={time} edit={edit} /> : null}
        onVersion={setVer}
        fps={doc.fps}
        duration={doc.duration}
        captions={doc.captions.map((c) => ({ ...c }))}
        captionStyle={doc.caption_style}
        effects={view.effects}
        cuts={playerCuts}
        trim={useFresh ? null : view.trim}
        length={edLength ?? undefined}
        outTime={edLength != null ? (x) => keptTime(appliedKeep, x, speed) : undefined}
        onTime={onTime}
        onPlaying={setPlaying}
        onSkip={onSkip}
        strip={strip}
        ticks={[...marks.map((m) => ({ t: m.a, b: m.b, tone: m.tone })), ...spans.map(([a, b]) => ({ t: a, b, tone: 'draft' as const }))]}
        onSelection={setSel}
        compare={compare}
        badge={holdC || (sourceTrim && renderedCmp) ? t('ce.original') : renderedCmp ? (renderedAfter ? t('ce.after') : t('fs.ai.rendering')) : before && !sameTimeline ? t('ce.before') : null}
        poster={poster ? <CoverPoster look={poster} /> : null}
        testId="editor-player"
      />
      )}
      {pickup && (
        <PickupStage
          item={id}
          clip={clip}
          doc={odoc}
          spot={pickup}
          onCancel={() => setPickup(null)}
          onDone={(r) => {
            setPickup(null);
            setDoc(r.doc as unknown as ChatDoc);
            reload();
            const pk = (r.doc.pickups ?? []).slice().sort((x, y) => y.start - x.start)[0];
            if (pk) window.setTimeout(() => pl.current?.seek(Math.max(0, pk.start - 1)), 150);
            ui.toast(t('pk.added', { text: r.text.slice(0, 40) }), {
              undo: async () => {
                await client?.undoOutput(id, clip);
                reload();
              },
            });
          }}
        />
      )}
      {flash && (
        <div key={flash.n} className="ce-flash" data-testid="skip-flash">
          <SkipForward className="ico" />
          {t('te.skippedS', { s: flash.secs.toFixed(1) })}
        </div>
      )}
    </section>
  );
  const missedButton = <MissedCaptions key={`missed:${dk}`} doc={odoc} busy={!!busy || pending} edit={edit} pause={() => pl.current?.pause()} />;
  const lowerEl = (
    <LowerPane
      tab={lowerTab}
      onTab={x => { if (!trimFilm || x !== 'timeline') pickTab(x); }}
      preset={split.layout.preset}
      onPreset={split.setPreset}
      correction={<>
        {!studio && missedButton}
        {client && odoc.engine === 'real' && (canFix || odoc.captions.some(c => c.added)) &&
        <CaptionTerms key={id + '/' + clip} client={client} item={id} disabled={!!busy || pending}
          from={find.q || (lastFix?.item === id && lastFix.clip === clip ? lastFix.from : '')}
          to={!find.q && lastFix?.item === id && lastFix.clip === clip ? lastFix.to : ''}
          pause={() => pl.current?.pause()} reload={reload} />}
      </>}
      chips={words.length ? <MarksChips doc={odoc} drafts={cuts.drafts} setDrafts={setTextDrafts} onJump={jumpWord} /> : null}
      search={
        words.length
          ? {
              open: find.open,
              q: find.q,
              n: hitStarts.length,
              setOpen: (v) => setFind((f) => ({ ...f, open: v, q: v ? f.q : '' })),
              setQ: (s) => setFind((f) => ({ ...f, q: s, k: -1 })),
              next: () => {
                if (!hitStarts.length) return;
                const k = (find.k + 1) % hitStarts.length;
                setFind((f) => ({ ...f, k }));
                jumpWord(hitStarts[k]);
              },
              cutAll: canCut ? () => setTextDrafts((d) => ({ words: { ...d.words, ...Object.fromEntries([...hits].map((i) => [i, d.words[i] ?? 'transcript'])) }, gaps: d.gaps })) : undefined,
            }
          : null
      }
      footer={
        <CutStatus
          s={save}
          note={pending || save.kind === 'saved' ? cutNote : null}
          onUndo={() => void undoSaved()}
          onRetry={() => void committer.retry()}
          onDiscard={() => {
            cuts.clear();
            setSave({ kind: 'idle' });
          }}
        />
      }
    >
      {lowerTab === 'transcript' ? (
        <TranscriptPane
          doc={odoc}
          time={time}
          playing={playing}
          drafts={cuts.drafts}
          setDrafts={setTextDrafts}
          seek={(x) => pl.current?.seek(x)}
          playFrom={(x) => {
            pl.current?.seek(x);
            pl.current?.play();
          }}
          fixed={fixed}
          canFix={canFix}
          fixWhyNot={doc.mode === 'flattened' ? t('te.fixBurned') : t('te.fixNoCaptions')}
          onFix={fixWord}
          onRestoreCut={(i) => void restoreCut(i)}
          onRestoreCuts={(ix) => void restoreAuto(ix)}
          transcribe={transcribe}
          hits={find.open ? hits : undefined}
          apiRef={tp}
          onSelection={setTsel}
          onPickup={createOn && doc.engine === 'real' && doc.mode === 'flattened' && doc.caps.audio !== false ? (x, k) => void startPickup(x, k) : undefined}
          onDiscardAll={() => pending && window.confirm(t('te.discardAll')) && (cuts.clear(), setSave({ kind: 'idle' }))}
        />
      ) : (
        <div className="ce-tl">
          <div className="ce-tl-main">
            <Timeline
              shots={clipShots.shots}
              shotSel={shotSel}
              onShot={setShotSel}
              doc={view}
              time={time}
              playing={playing}
              selection={sel}
              selectedFx={fxSel}
              strip={strip}
              stripFailed={stripFailed}
              selectFilm={trimFilm}
              transcribe={strip?.has_audio === false || doc.caps.audio === false ? null : transcribe}
              defs={effects}
              pending={spans}
              fill
              header={
                marks.some((m) => m.tone === 'draft') || doc.steps.length || pending ? (
                  <>
                    <span className="lg">
                      <i className="d" />
                      {t('ce.legend.draft')}
                    </span>
                    <span className="lg">
                      <i className="a" />
                      {t('ce.legend.applied')}
                    </span>
                    {preview.compare && <span>{t('ce.holdC')}</span>}
                  </>
                ) : doc.words.length ? (
                  <span>{t('ce.tlHint')}</span>
                ) : null
              }
              markers={marks}
              onMarker={(turn) => (split.openChat(), chat.current?.focusTurn(turn))}
              onSeek={(x) => pl.current?.seek(x)}
              onSelect={(s) => {
                setSel(s);
                pl.current?.setSelection(s);
              }}
              onSelectFx={(f) => {
                setFxSel(f);
                if (f) setTab('effects');
              }}
              onMoveFx={(fx, start, end) => void edit([{ op: 'effect_update', id: fx.id, start, end }])}
              onTrim={(a, b) => void edit([{ op: 'trim', start: a, end: b }])}
            />
          </div>
          {shotSel != null && clipShots.shots.find((x) => x.i === shotSel) && (
            <ShotPop item={id} shot={clipShots.shots.find((x) => x.i === shotSel)!} onClose={() => setShotSel(null)} onChanged={clipShots.reload} />
          )}
        </div>
      )}
    </LowerPane>
  );
  const pinEl = pinItem ? (
    <PinnedQuestion
      key={pinItem.key}
      item={pinItem}
      primary={primary === 'export' || (studio ? !ai.open : split.collapsed)}
      items={inbox.items}
      clip={clip}
      seek={(x) => {
        pl.current?.seek(Math.max(0, x - 3));
        pl.current?.play();
      }}
      onSkip={() => (triage ? triageStep(inbox.items, 1) : studio ? undefined : history.back())}
      words={odoc.words}
      onPreviewCuts={setPinCuts}
    />
  ) : null;
  // what was already done to the clip by itself (the recording's cleanup, the AI's calls), each with Undo / Change
  const madeEl = (
    <>
      <AutoCleanCard doc={odoc} restore={restoreAuto} />
      <DecidedCard item={id} clip={clip} words={odoc.words} seek={(x) => pl.current?.seek(x)} />
    </>
  );
  const chatEl = (
    <ChatPanel review={review} setReview={setReview} alwaysReview={alwaysReview}
      ref={chat}
      item={id}
      clip={clip}
      doc={doc}
      defs={effects}
      time={time}
      sel={sel}
      fxSel={fxSel}
      onClearSel={() => (setSel(null), pl.current?.setSelection(null))}
      onClearFx={() => setFxSel(null)}
      seek={(x) => pl.current?.seek(x)}
      playRange={playRange}
      pause={() => pl.current?.pause()}
      reload={reload}
      onDrafts={setDrafts}
      onPreview={onPreview}
      onPrimary={setPrimary}
      flush={flushCuts}
      holdRender={auto.hold}
      collapsed={studio ? false : split.collapsed}
      onToggle={studio ? () => setAi((a) => ({ ...a, open: false })) : split.toggleChat}
      lead={lowerTab === 'transcript' && words.length ? t('te.chatLead') : null}
      textSuggestions={textSugs}
      exportPrefer={exportPrefer}
      onShowInTranscript={(x) => {
        pickTab('transcript');
        pl.current?.seek(x);
        window.setTimeout(() => {
          const i = odoc.words.findIndex((w) => w.te >= x);
          if (i >= 0) tp.current?.reveal(i);
        }, 80);
      }}
      pinned={studio ? null : pinEl}
      top={studio ? null : madeEl}
    />
  );
  const drawerEl = drawer ? (
      <section className="ce-drawer" data-testid="edit-panel">
        <div className="dh">
          <b>{t('ce.drawer.title')}</b>
          <span className="sp" />
          <button className="btn ghost icon sm" onClick={() => setDrawer(false)} aria-label={t('ce.drawer.close')} data-testid="close-precise">
            <X className="ico" />
          </button>
        </div>
        <nav className="tabs4" role="tablist">
          {TABS.map(([k, label]) => (
            <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)} data-testid={`etab-${k}`}>
              {t(label)}
            </button>
          ))}
        </nav>
        <div className="body">
          {tab === 'trim' && <TrimPanel doc={view} time={time} sel={sel} edit={edit} onClearSel={() => (setSel(null), pl.current?.setSelection(null))} />}
          {dockTimeline && <div className="cs-lower">{lowerEl}</div>}
          {tab === 'effects' && <EffectsPanel key={dk} doc={odoc} enabled={!busy && !pending && !other}
            shots={clipShots.shots} previewHost={studio ? trialHost.current : null}
            onFocusPoint={studio ? pick => {
              pl.current?.pause();
              setFocusTarget(pick ? {pick} : null);
            } : undefined}
            pause={() => pl.current?.pause()} defs={effects} time={time} sel={sel} fxSel={fxSel} setFxSel={setFxSel} edit={edit} firstWord={firstWord} />}
          <Edits doc={odoc} onUndoTo={(k) => void undo(doc.steps.length - k)} />
          <HandEdits doc={odoc} edit={edit} />
        </div>
      </section>
  ) : null;
  if (studio) {
    const finishOpen = delivery && !drawer && !ai.open;
    const switchMode = (finish: boolean) => {
      setDelivery(finish);
      setDrawer(false);
      setAi(a => ({ ...a, open: false }));
      if (rightCol.current) rightCol.current.scrollTop = 0;
    };
    const say = (text: string) => {
      const x = text.trim();
      if (!x) return;
      // a slash command (/model, /help ...) is this clip chat's, never a request for the project's AI
      const slash = x.startsWith('/');
      setAi({ open: true, all: slash ? false : ai.all, text: '' });
      if (!ai.all || slash) window.setTimeout(() => chat.current?.send(x), 30);
    };
    const projClips = (hist.data?.items.find((x) => x.id === id) ? place?.pos?.[1] : null) ?? null;
    return (
      <>
      {/* Review in a row: where she is in the walk ("3 of 12"), Skip / Next - above the page */}
      {triage && q.triage === '1' && <TriageBar item={triageItem} items={inbox.items} />}
      <div className={`cs cs-flow ${ai.open ? 'ai-open' : ''} ${notice ? 'has-notice' : ''}`} data-testid="editor" data-layout="studio">
        <header className="cs-top" data-testid="studio-header">
          <div className="cs-title">
            <span className="cs-where muted clamp1" data-testid="studio-where">
              {/* where the clip lives: its collection (a goal's video), else its row in the list - by the exact project
                  id, never the old per-project page */}
              <a href={project?.goal ? goalHref(project.goal, project.goal_video ?? undefined) : selHref(id)} title={t('st.details')} data-testid="studio-details">
                {place?.project ?? (project ? plainProject(project) : '')}
              </a>
              {place?.pos ? ` · ${place.pos[0]}/${place.pos[1]}` : ''}
              <span className="cs-len num" data-testid="editor-length">
                {' · '}
                {pending && Math.abs(durNow - durAfter) > 0.05 ? (
                  <>
                    {fmtClock(durNow)} <span className="arrow">→ {fmtClock(durAfter)}</span>
                  </>
                ) : (
                  fmtLen(durNow || doc.duration)
                )}
              </span>
            </span>
            <span className="cs-name">
              <ClipTitle item={id} clip={clip} title={doc.title} custom={doc.title_custom} onSaved={reload} project={project} pos={place?.pos} />
              {pinItem && <span className="cs-ask" data-testid="studio-ask-chip">{t('st.askChip')}</span>}
              <RenderPill s={auto.state} onRetry={auto.now} />
            </span>
          </div>
          <div className="cs-actions">
            <div className="grp">
              <button className="btn ghost icon" disabled={!doc.undo && !(pending && cuts.canUndo)} onClick={() => (resetAudition(), pending && cuts.canUndo ? cuts.undo() : void undo())} aria-label={t('c.undo')} data-tip={`${t('c.undo')} · ${keyHint('⌘Z')}`} data-tip-below data-testid="editor-undo">
                <Undo2 className="ico" />
              </button>
              <button className="btn ghost icon" disabled={!doc.redo && !cuts.canRedo} onClick={() => (resetAudition(), cuts.canRedo ? cuts.redo() : void undo(1, true))} aria-label={t('c.redo')} data-tip={`${t('c.redo')} · ${keyHint('⇧⌘Z')}`} data-tip-below data-testid="editor-redo">
                <Redo2 className="ico" />
              </button>
            </div>
            <button className={`btn ghost ${drawer ? 'toggle on' : ''}`} onClick={() => { setAi(a => ({ ...a, open: false })); setDrawer(!drawer); }} aria-pressed={drawer} aria-label={t('ce.precise')} data-tip={`${t('ce.preciseTip')} · E`} data-tip-below data-testid="toggle-precise">
              <SlidersHorizontal className="ico" />
              <span className="lbl">{t('ce.precise')}</span>
            </button>
            {finishing && <FinishButton item={id} clip={clip} flush={flushCuts} primary={!pinItem} platforms={postPfs} onDone={reload} hold={auto.hold} />}
            <button className="btn" onClick={() => openExport()} disabled={doc.caps.export === false} aria-label={t('st.exportFile')} data-tip={t('st.exportFile')} data-tip-below data-testid="editor-export">
              <Upload className="ico" />
              <span className="lbl">{t('st.exportFile')}</span>
            </button>
            <button className={`btn ${finishOpen ? 'toggle on' : pinItem || finishing ? '' : 'primary'}`} onClick={() => switchMode(!finishOpen)} aria-pressed={finishOpen} data-testid="flow-delivery">
              <CalendarClock className="ico" />
              {finishOpen ? t('flow.edit') : t('flow.finish')}
            </button>
            {more}
          </div>
        </header>
        {notice}
        {picking && <SchedulePicker s={sched} onClose={() => setPicking(false)} />}
        <div className="cs-body" ref={bodyRef} style={{ ['--cs-player' as string]: `${playerPane.size}px`, ['--cs-ai' as string]: `${aiPane.size}px` }}>
          <section className="cs-left" ref={leftCol} aria-label={t('st.playerCol')}>
            <div className="flow-meta">
              {reviewButton}
              {!other && missedButton}
              <span data-testid="flow-current">{t('flow.viewing')} · {other?.file.aspect ?? playingFile?.aspect}</span>
              {audition?.key === dk && !other && (pending || save.kind === 'saved') &&
                <button className="btn sm" data-testid="flow-replay" onClick={() => playRange(audition.a, audition.b)}>{t('flow.audition')}</button>}
              {focusActive && <button className="btn sm" onClick={() => setFocusTarget(null)}>{t('flow.pick')} ×</button>}
              {pair && !focusActive && <button className="btn ghost sm" aria-pressed={sideBySide} data-testid="flow-compare" onClick={() => setSideBySide(!sideBySide)}>
                {sideBySide ? t('flow.single') : t('flow.compare')}
              </button>}
            </div>
            {stageEl}
            <div ref={trialHost} className="flow-screen" />
          </section>
          <Splitter
            orient="col"
            sign={1}
            state={{ size: playerPane.size, collapsed: false }}
            spec={playerPane.spec}
            room={body.w ? body.w - 1 - RIGHT_MIN : undefined}
            onChange={playerPane.set}
            onReset={playerPane.reset}
            label={t('st.playerResize')}
            tip={t('lay.dragTip')}
            testId="studio-player-split"
          />
          <section className="cs-right" ref={rightCol}>
            <div className="flow-cut" hidden={drawer || delivery}>
            {pinEl && <div className="cs-ask-card" data-testid="studio-question">{pinEl}</div>}
            <div className="cs-made">{madeEl}</div>
            {!dockTimeline && <div className="cs-lower">{lowerEl}</div>}
              <details className="flow-style" data-testid="flow-style">
                <summary>{t('flow.style')}</summary>
                <div className="ci">
              {!other && onPrimary && odoc.files[0] && odoc.caps.effects && <StyleStudio item={id} clip={clip} pause={() => pl.current?.pause()} key={JSON.stringify([id,clip,odoc.files[0].path])} doc={odoc} edit={edit} disabled={!!busy || pending || !!preview.ops?.length} />}
              <div className="ci-sec">
                <span className="ci-lbl">{t('ci.captions')}</span>
                <CaptionLooks doc={odoc} edit={edit} time={time} noSpeech={noSpeech} />
              </div>
                </div>
              </details>
            </div>
            {!ai.open && drawerEl}
            <div className="flow-out" hidden={!finishOpen}>
            <div className="ci cs-media">
              <div className="flow-review">
                {!other && onPrimary && <CaptionDelivery pause={() => pl.current?.pause()} key={dk} doc={odoc} disabled={!!busy || pending || !!preview.ops?.length} />}
                <ShareButton item={id} clips={shareSelection} testId="editor-share" />
                <a className="btn ghost" data-testid="editor-replies" href="#/inbox/review?feedback=1">{t('inbox.replies')}</a>
              </div>
              <div className="ci-sec">
                <span className="ci-lbl">{t('ci.versions')}</span>
                <VersionSwitcher doc={odoc} files={files} playing={playingFile?.aspect} platforms={postPfs} onPlay={playMine} onExport={openExport} edit={edit} lang={langs.mine} others={langs.others} other={other} onPlayOther={setOther} />
              </div>

              <div className="ci-sec">
                <span className="ci-lbl">{t('st.coverHint')}</span>
                <ClipCovers doc={odoc} strip={strip} time={time} edit={editV} />
              </div>
              <ClipFill item={id} clip={clip} onRemade={reload} />
              <ClipVisualsRedo item={id} clip={clip} />
              <ClipVoice item={id} clip={clip} />
              {odoc.imported && <ClipImported doc={odoc} item={id} clip={clip} strip={strip} edit={edit} onSeek={(x) => pl.current?.seek(x)} />}
            </div>
            <div className="ci cs-post">
              <div className="flow-label">{t('flow.currentPost')}</div>

              <ClipScheduleView s={sched} compact files={files} button={false} />
              {[...new Set(postPfs)].map(pf => {
                const path = sched.g?.posts.find(x => x.enabled !== false && x.platform.split(':')[0] === pf)?.video_path;
                const actual = (path ? files.find(f => f.path === path) : versionFor(pf, files))?.aspect;
                const target = EXPORT_PLATFORMS.find(p => p.id === pf)?.aspect;
                if (!actual || !target || actual === target) return null;
                return <div key={pf} className="ci-note" data-testid="flow-format">
                  {pfName(pf)} · {t('flow.currentOnly', {actual, target})}
                  {doc.caps.export !== false && <button className="btn sm" onClick={() => openExport([pf])}>{t('flow.reviewFormat',{target})}</button>}
                </div>;
              })}
              <ClipCopyRewrite item={id} clip={clip} onDone={sched.reload} imported={!!odoc.imported} />
            </div>
            {sched.g ? (
              <button className="btn" onClick={() => document.querySelector('[data-testid=ci-schedule]')?.scrollIntoView({ block: 'center', behavior: 'smooth' })} title={sched.scheduledWhen ?? undefined} data-testid="studio-scheduled">
                <CalendarClock className="ico" />
                <span className="clamp1">{sched.scheduledWhen}</span>
              </button>
            ) : (
              // one filled button: the question's answer while one waits, else Finish while a recording is not made
              // yet, else Schedule
              // no platform on yet: it opens the platform picker in place (never a disabled button with its reason in a tip)
              <button className={`btn ${pinItem || finishing ? '' : 'primary'}`} disabled={!sched.loaded} aria-busy={!sched.loaded || undefined} onClick={() => (sched.pfs.length ? void sched.scheduleNow() : setPicking(true))} title={sched.when ? t('ci.schedule', { when: sched.when }) : undefined} aria-haspopup={sched.pfs.length ? undefined : 'dialog'} data-testid="studio-schedule">
                <CalendarClock className="ico" />
                {t('st.schedule')}
              </button>
            )}
            </div>
          </section>
          <aside className="cs-ai-pane" aria-hidden={!ai.open} inert={!ai.open} data-testid="studio-ai-pane">
            <Splitter
              orient="col"
              sign={-1}
              state={{ size: aiPane.size, collapsed: false }}
              spec={aiPane.spec}
              room={body.w ? body.w - 160 : undefined}
              onChange={aiPane.set}
              onReset={aiPane.reset}
              label={t('st.aiResize')}
              tip={t('lay.dragTip')}
              testId="studio-ai-split"
            />
            <div className="cs-ai-hd">
              <div className="seg" role="radiogroup" aria-label={t('st.ai.scope')}>
                <button role="radio" aria-checked={!ai.all} className={!ai.all ? 'on' : ''} onClick={() => setAi((a) => ({ ...a, all: false }))} data-testid="studio-ai-one">
                  {t('st.ai.one')}
                </button>
                <button role="radio" aria-checked={ai.all} className={ai.all ? 'on' : ''} onClick={() => setAi((a) => ({ ...a, all: true }))} data-testid="studio-ai-all">
                  {t('st.ai.all', { n: projClips ?? 1 })}
                </button>
              </div>
              <span className="sp" />
              <button className="btn ghost icon sm" onClick={() => setAi((a) => ({ ...a, open: false }))} aria-label={t('c.close')} data-testid="studio-ai-close">
                <X className="ico" />
              </button>
            </div>
            <div className={`cs-ai-body ${ai.all ? 'all' : 'one'}`}>
              {chatEl}
              {ai.all && <AllClipsAI item={id} onApplied={reload} />}
            </div>
          </aside>
        </div>
        {/* one request box: the bar below, or the conversation's own box while it is open */}
        {!ai.open && (
        <footer className="cs-ai">
          <Sparkle className="ico" />
          <input
            className="cs-ai-input"
            value={ai.text}
            placeholder={t('st.ai.placeholder')}
            onChange={(e) => setAi((a) => ({ ...a, text: e.target.value }))}
            onFocus={() => ai.all && setAi((a) => ({ ...a, open: true }))}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                e.preventDefault();
                say(ai.text);
              }
              if (e.key === 'Escape') setAi((a) => ({ ...a, open: false }));
            }}
            aria-label={t('st.ai.placeholder')}
            data-testid="studio-ai-input"
          />
          <label className="lab-actions" title={t('lab.review')}><input type="checkbox" checked={alwaysReview || review} disabled={alwaysReview} onChange={e=>setReview(e.target.checked)}/>{t('lab.first')}</label>
          <button className="btn sm" onClick={() => say(t('st.ai.tighterPrompt'))} data-testid="studio-ai-tighter">
            {t('st.ai.tighter')}
          </button>
          <button className={`btn sm ${ai.open ? 'toggle on' : ''}`} onClick={() => setAi((a) => ({ ...a, open: !a.open }))} aria-pressed={ai.open} data-testid="studio-ai-toggle">
            {t('st.ai.open')}
          </button>
        </footer>
        )}
      </div>
      </>
    );
  }
  return (
    <div className={`ce-wrap ${triage && q.triage ? 'triage' : ''}`}>
      {triage && q.triage === '1' && <TriageBar item={triageItem} items={inbox.items} />}
      <div className={`ce ${split.collapsed ? 'cc-folded' : ''}`} data-testid="editor" style={{ ['--ce-chat' as string]: `${split.collapsed ? 48 : split.layout.chatW}px` }}>
        <header className="ce-top">
          <a className="btn ghost icon sm" href={projectHref(id)} aria-label={t('c.back')} data-testid="editor-back">
            <ArrowLeft className="ico" />
          </a>
          <nav className="ux-crumbs ce-crumbs" aria-label={t('nav.where')} data-testid="editor-breadcrumb">
            <a className="crumb" href={projectHref(id)} data-testid="crumb-project">
              {project ? plainProject(project) : t('nav.projects')}
            </a>
            <ChevronRight className="ico sep" />
            <span className="crumb here">
              {doc.cover && <img src={media(doc.cover, doc.cover_v)} alt="" />}
              <ClipTitle item={id} clip={clip} title={doc.title} custom={doc.title_custom} project={project} pos={place?.pos} />
            </span>
          </nav>
          {doc.recording && <TakesMenu doc={odoc} />}
          <span className="meta" data-testid="editor-length">
            {pending && Math.abs(durNow - durAfter) > 0.05 ? (
              <>
                {fmtClock(durNow)} <span className="arrow">→ {fmtClock(durAfter)}</span>
              </>
            ) : (
              fmtClock(durNow || doc.duration)
            )}{' '}
            · {/^\d+:\d+$/.test(aspect ?? '') ? aspect! : t('c.original')}
          </span>
          <RenderPill s={auto.state} onRetry={auto.now} />
          <span className="sp" />
          <ShareButton item={id} clips={shareSelection} label={false} className="btn ghost icon sm" testId="editor-share" />
          <div className="grp">
            <button className="btn ghost icon sm" disabled={!doc.undo && !(pending && cuts.canUndo)} onClick={() => (resetAudition(), pending && cuts.canUndo ? cuts.undo() : void undo())} aria-label={t('c.undo')} data-tip={`${t('c.undo')} · ${keyHint('⌘Z')}`} data-testid="editor-undo">
              <Undo2 className="ico" />
            </button>
            <button className="btn ghost icon sm" disabled={!doc.redo && !cuts.canRedo} onClick={() => (resetAudition(), cuts.canRedo ? cuts.redo() : void undo(1, true))} aria-label={t('c.redo')} data-tip={`${t('c.redo')} · ${keyHint('⇧⌘Z')}`} data-testid="editor-redo">
              <Redo2 className="ico" />
            </button>
          </div>
          <button className={`btn ghost ${drawer ? 'toggle on' : ''}`} onClick={() => setDrawer(!drawer)} aria-pressed={drawer} data-tip={`${t('ce.preciseTip')} · E`} data-testid="toggle-precise">
            <SlidersHorizontal className="ico" />
            {t('ce.precise')}
          </button>
          {finishing && <FinishButton item={id} clip={clip} flush={flushCuts} primary={primary === 'export' && !pinItem} platforms={postPfs} onDone={reload} hold={auto.hold} />}
          {reviewButton}
          <button className={`btn ${primary === 'export' && !finishing && !pinItem ? 'primary' : ''}`} onClick={() => (setExportPrefer(postPfs.length ? postPfs : null), split.openChat(), chat.current?.openCard('export'))} disabled={doc.caps.export === false} data-testid="editor-export">
            <Upload className="ico" />
            {t('ce.export')}
          </button>
        </header>
        <main className="ce-main ce-split3" ref={split.ref} style={{ gridTemplateRows: stageRows }}>
          {stageEl}
          <Splitter
            orient="row"
            sign={1}
            className="ce-hsplit"
            state={{ size: split.stage, collapsed: false }}
            spec={stageSpec}
            perPx={split.height ? 1 / split.height : 0.002}
            step={0.04}
            bigStep={0.12}
            onChange={(x) => split.setStage(x.size)}
            onReset={split.reset}
            label={t('te.dividerTip', { key: keyHint('⌘2') })}
            tip={t('te.dividerTip', { key: keyHint('⌘2') })}
            testId="split-divider"
          />
          {lowerEl}
        </main>
        {split.collapsed ? (
          <span className="ce-split-line" aria-hidden />
        ) : (
          <Splitter
            orient="col"
            sign={-1}
            className="ce-split"
            state={{ size: split.layout.chatW, collapsed: false }}
            spec={{ def: 400, min: CHAT_MIN, max: CHAT_MAX }}
            onChange={(x) => split.setChatW(x.size)}
            onReset={() => split.setChatW(400)}
            label={t('ce.resize')}
            tip={t('lay.dragTip')}
            testId="chat-resize"
          />
        )}
        <div className="ce-right" ref={rightRef} style={{ ['--ci-h' as string]: `${infoPane.size}px` }}>
          {!split.collapsed && (
            <button className="ci-toggle" onClick={() => setInfo((v) => !v)} aria-expanded={info} data-testid="clip-info-toggle">
              {info ? <ChevronDown className="ico" /> : <ChevronRight className="ico" />}
              {t('ci.show')}
            </button>
          )}
          {!split.collapsed && info && <ClipInfoPanel doc={odoc} strip={strip} time={time} edit={editV} sched={sched} item={id} clip={clip} onRemade={reload} />}
          {!split.collapsed && info && (
            <Splitter
              orient="row"
              sign={1}
              state={{ size: infoPane.size, collapsed: false }}
              spec={infoPane.spec}
              room={rightBox.h ? rightBox.h - 220 : undefined}
              onChange={infoPane.set}
              onReset={infoPane.reset}
              label={t('ce.infoResize')}
              tip={t('lay.dragTip')}
              testId="info-split"
            />
          )}
          {chatEl}
        </div>
        {drawerEl}
      </div>
    </div>
  );
}

type EditFn = (ops: EditOp[], undoToast?: boolean) => Promise<boolean>;

/** The AI bar's 「全部 N 条一起改」: the project-level AI over every finished clip of this one's project. */
function AllClipsAI({ item, onApplied }: { item: string; onApplied: () => void }) {
  const { data } = useLoad((c) => c.clips(item), [item]);
  const clips = (data?.clips ?? []).filter((c) => !c.extra && c.files.length && c.state !== 'running' && c.state !== 'queued');
  return <ProjectAIPanel item={item} clips={clips} onApplied={onApplied} testId="studio-project-ai" />;
}

function TrimPanel({ doc, time, sel, edit, onClearSel }: { doc: OutputDoc; time: number; sel: { a: number; b: number } | null; edit: EditFn; onClearSel: () => void }) {
  const a = doc.trim?.start ?? 0;
  const b = doc.trim?.end ?? doc.duration;
  const snap = (x: number) => snapEdge(doc.words, x);
  return (
    <div className="col" style={{ gap: 16 }} data-testid="trim-panel">
      <div className="field4">
        <span className="lbl">{t('editor.tab.trim')}</span>
        <b style={{ fontWeight: 500 }} className="num" data-testid="trim-range">
          {t('editor.keep', { a: fmtClock(a, true), b: fmtClock(b, true) })}
        </b>
        <div className="row">
          <button className="btn" disabled={!doc.caps.trim} onClick={() => void edit([{ op: 'trim', start: snap(time), end: b }])} data-testid="trim-start-here">
            {t('editor.startHere')}
          </button>
          <button className="btn" disabled={!doc.caps.trim} onClick={() => void edit([{ op: 'trim', start: a, end: snap(time) }])} data-testid="trim-end-here">
            {t('editor.endHere')}
          </button>
          {doc.trim && (
            <button className="btn ghost" onClick={() => void edit([{ op: 'trim', start: null, end: null }])}>
              {t('editor.resetTrim')}
            </button>
          )}
        </div>
      </div>
      {doc.caps.cut !== false && (
        <div className="field4">
          <span className="lbl">{t('editor.cuts', { n: doc.cuts.length })}</span>
          <span className="muted">{t(doc.words.length ? 'editor.cutHint' : 'editor.cutTimeHint')}</span>
          <div className="row">
            <span className="muted num sp">{sel ? t('editor.selection', { a: fmtClock(sel.a, true), b: fmtClock(sel.b, true) }) : t('editor.noSelection')}</span>
            <button
              className="btn"
              disabled={!sel}
              onClick={async () => {
                if (sel && (await edit([{ op: 'cut', start: sel.a, end: sel.b }], true))) onClearSel();
              }}
              data-testid="cut-selection"
            >
              <Scissors className="ico" />
              {t('editor.cutSel')}
            </button>
          </div>
          {doc.cuts.map((c) => (
            <div key={c.index} className="row oplist">
              <span className="num sp">
                {fmtClock(c.start, true)} – {fmtClock(c.end, true)}
              </span>
              <button className="btn ghost sm" onClick={() => void edit([{ op: 'cut_remove', index: c.index }], true)} aria-label={t('c.remove')}>
                <Trash2 className="ico" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function paramLabel(key: string, sch: { 'x-zh'?: string }): string {
  const k = `fxp.${key}` as MessageKey;
  const own = t(k);
  if (own !== k) return own;
  return getLang() === 'zh-CN' && sch['x-zh'] ? sch['x-zh'].replace(/\s*[(（].*$/, '') : humanizeParam(key);
}

const transitionNames: Record<string, MessageKey> = {
  tear: 'editor.tear',
  'paper-rise': 'editor.paperRise',
  'split-reveal': 'editor.splitReveal',
  'film-strips': 'editor.filmStrips',
};

function transitionLabel(id: string): string {
  return Object.hasOwn(transitionNames, id) ? t(transitionNames[id]) : id;
}

function EffectsPanel({
  shots,
  previewHost,
  enabled,
  pause,
  onFocusPoint,
  doc,
  defs,
  time,
  sel,
  fxSel,
  setFxSel,
  edit,
  firstWord,
}: {
  doc: OutputDoc;
  defs: EffectDef[];
  shots: { t0: number; t1: number }[];
  previewHost: HTMLDivElement | null;
  enabled: boolean;
  pause: () => void;
  onFocusPoint?: (pick: ((x: number, y: number) => void) | null) => void;
  time: number;
  sel: { a: number; b: number } | null;
  fxSel: string | null;
  setFxSel: (id: string | null) => void;
  edit: EditFn;
  firstWord?: string;
}) {
  const [q, setQ] = useState('');
  const [cat, setCat] = useState('');
  const [pick, setPick] = useState<string | null>(null);
  const [params, setParams] = useState<Record<string, unknown>>({});
  const cats = [...new Set(defs.map((d) => d.category ?? 'other'))];
  const card = useRef<HTMLDivElement>(null);
  const requested = useRef<string | undefined>(undefined);
  const term = q.trim().toLowerCase().replace(/[-_]+/g, ' ');
  const variants = (d: EffectDef) => (d.params.transition?.enum ?? []).filter((id) =>
    term && (id.replace(/-/g, ' ').includes(term) || transitionLabel(id).toLowerCase().includes(term)));
  const shown = defs.filter((d) => (!cat || d.category === cat) && (!term ||
    [d.label.en, d.label.zh, d.id, effectLabel(d.id, d.label)].some((v) => v.toLowerCase().replace(/[-_]+/g, ' ').includes(term)) ||
    variants(d).length > 0));
  const choose = (d: EffectDef) => {
    onFocusPoint?.(null);
    const matches = variants(d);
    const variant = matches.length === 1 ? matches[0] : undefined;
    if (pick === d.id && variant && params.transition !== variant) {
      setParams((prev) => ({ ...prev, transition: variant }));
      card.current?.scrollIntoView({ block: 'nearest' });
      return;
    }
    requested.current = variant;
    setPick(pick === d.id ? null : d.id);
  };
  useLayoutEffect(() => {
    if (pick) card.current?.scrollIntoView({ block: 'nearest' });
  }, [pick]);
  const def = defs.find((d) => d.id === pick);
  const inst = doc.effects.find((e) => e.id === fxSel);
  const instDef = inst ? defs.find((d) => d.id === inst.effect) : undefined;
  useEffect(() => {
    if (!def) return;
    const p: Record<string, unknown> = {};
    for (const [k, s] of Object.entries(def.params)) p[k] = s.default ?? (s.type === 'string' ? '' : null);
    if (requested.current && def.params.transition?.enum?.includes(requested.current)) p.transition = requested.current;
    if ('text' in def.params && !p.text && firstWord) p.text = firstWord;
    setParams(p);
  }, [def, firstWord]);
  const { client } = useEngine();
  const [trial, setTrial] = useState<{ key: string; path?: string; nonce?: number; error?: string; op: EditOp; at: number } | null>(null);
  const [join, setJoin] = useState<number | null>(null);
  const keep = segments(doc.duration, doc.cuts, doc.trim);
  const joins = keep.slice(1).flatMap(([start,end],i) =>
    Math.min(end - start, keep[i][1] - keep[i][0]) * 0.45 >= 0.05 ? [keep[i][1]] : []);
  const isJoin = def?.id === 'xfade-joins';
  const point = isJoin ? (joins.find(x => x === join) ?? [...joins].sort((a,b) => Math.abs(a-time) - Math.abs(b-time))[0]) : time;
  const fixed = def?.id === 'punch-in' && params.hold === 'frame';
  const [rangeMode, setRangeMode] = useState('');
  const part = keep.find(([a,b]) => time >= a && time < b);
  const shot = shots.find(s => time >= s.t0 && time < s.t1);
  const local = part && (shot || keep.length > 1) ? {
    a: Math.max(part[0], shot?.t0 ?? 0), b: Math.min(part[1], shot?.t1 ?? doc.duration)
  } : null;
  const ranges = [
    ...(local ? [{ id: 'shot' as const, ...local }] : []),
    ...(sel ? [{ id: 'selection' as const, ...sel }] : []),
    { id: 'full' as const, a: doc.trim?.start ?? 0, b: doc.trim?.end ?? doc.duration },
  ];
  const range = fixed ? ranges.find(r => r.id === rangeMode) ?? (rangeMode ? null : ranges[0]) : null;
  const unavailable = point == null || (fixed && !range);
  const trialKey = JSON.stringify([doc.item, doc.id, doc.steps, doc.files[0]?.v, pick, params, isJoin ? point : null, sel, range]);
  const currentTrial = trial?.key === trialKey ? trial : null;
  const trialPlayer = currentTrial?.path && <div className="flow-screen-film" data-testid="flow-screen-film">
    <video controls autoPlay playsInline data-testid="fx-trial-video" key={currentTrial.nonce} src={media(currentTrial.path, currentTrial.nonce)}
      onLoadedMetadata={e => { e.currentTarget.currentTime = Math.min(Math.max(0,e.currentTarget.duration - 1),currentTrial.at); }}
      onPlay={pause} onError={() => setTrial({ ...currentTrial, path: undefined, error: t('player.cantPlay') })} />
    <div className="row">
      <span className="sp">{t('flow.testNote')}</span>
      <button className="btn" data-testid="fx-trial-close" onClick={() => setTrial(null)}>{t('c.close')}</button>
      <button className="btn primary" disabled={!enabled} data-testid="fx-apply-trial" onClick={async () => {
        if (await edit([currentTrial.op],true)) setTrial(null);
      }}>{t('flow.applyFx')}</button>
    </div>
  </div>;
  const request = useRef(0);
  const tryEffect = async () => {
    if (!def || !client || !enabled || unavailable) return;
    pause();
    const op: EditOp = { op: 'effect_add', effect: def.id, start: range?.a ?? (isJoin || !sel ? point : sel.a),
      ...(range ? { end: range.b } : !isJoin && sel ? { end: sel.b } : {}),
      params: Object.fromEntries(Object.entries(params).filter(([,v]) => v !== '' && v != null)) };
    const job = ++request.current;
    if (isJoin) setJoin(point);
    const base = { key: trialKey, op, at: Math.max(0, keptTime(keep, op.start, doc.speed || 1) - 1.1) };
    setTrial(base);
    try {
      const result = await client.renderOutput(doc.item, doc.id, { quality: 'preview', with_ops: [op] });
      const path = result.targets[0]?.file;
      if (!path || !result.compare) throw Error(t('player.cantPlay'));
      if (job === request.current) setTrial({ ...base, path, nonce: Date.now() });
    } catch (error) {
      if (job === request.current) setTrial({ ...base, error: errText(error) });
    }
  };
  const add = async (where: 'playhead' | 'sel') => {
    if (!def) return;
    if (unavailable) return;
    const start = range?.a ?? (isJoin ? point : where === 'sel' && sel ? sel.a : time);
    const op: EditOp = { op: 'effect_add', effect: def.id, start: Math.round(start * 1000) / 1000, params: Object.fromEntries(Object.entries(params).filter(([, v]) => v !== '' && v !== null)) };
    if (range) op.end = range.b;
    else if (where === 'sel' && sel) op.end = sel.b;
    await edit([op]);
  };
  return (
    <div className="col" style={{ gap: 16 }} data-testid="effects-panel">
      {doc.caps.effects === false ? (
        <div className="note">{t('editor.fxOff')}</div>
      ) : (
        <>
          <input className="inp" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('editor.fxSearch')} aria-label={t('editor.fxSearch')} />
          <div className="row" style={{ flexWrap: 'wrap', gap: 6 }}>
            <button className={`chip ${!cat ? 'on' : ''}`} onClick={() => setCat('')}>
              {t('editor.fxAll')}
            </button>
            {cats.map((c) => (
              <button key={c} className={`chip ${cat === c ? 'on' : ''}`} onClick={() => setCat(c)}>
                {t(`fx.cat.${c}` as MessageKey) === `fx.cat.${c}` ? c : t(`fx.cat.${c}` as MessageKey)}
              </button>
            ))}
          </div>
          <div className="fxgrid" data-testid="fx-catalogue">
            {shown.map((d) => (
              <button key={d.id} className={`fx ${pick === d.id ? 'on' : ''}`} onClick={() => choose(d)} aria-expanded={pick === d.id} title={getLang() === 'zh-CN' ? d.description?.zh : d.description?.en} data-testid="fx-item" data-fx={d.id}>
                <span className={`pv ${previewKind(d)}`}>
                  {d.thumbnail ? <img src={window.desk.mediaUrl(d.thumbnail)} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover' }} /> : <i>{previewGlyph(d)}</i>}
                </span>
                <span className="clamp1">{effectLabel(d.id, d.label)}</span>
              </button>
            ))}
          </div>
          {def && (
            <div ref={card} className="card" style={{ padding: 12, scrollMarginBlock: 10 }} data-testid="fx-params">
              <b style={{ fontWeight: 500 }}>{effectLabel(def.id, def.label)}</b>
              <div className="muted">{def.id === 'xfade-joins' ? t('editor.joinHint') : getLang() === 'zh-CN' ? def.description?.zh : def.description?.en}</div>
              {isJoin && (joins.length ? <select className="inp" data-testid="fx-join" aria-label={t('editor.joinHint')}
                value={point} onChange={ev => setJoin(Number(ev.target.value))}>
                {joins.map(x => <option value={x} key={x}>{t('flow.join', { time: fmtClock(x,true) })}</option>)}
              </select> : <p role="status">{t('flow.needsJoin')}</p>)}
              {def.id === 'punch-in' && onFocusPoint && <button className="btn sm" data-testid="fx-focus" onClick={() =>
                { setTrial(null); onFocusPoint((x,y) => setParams(current => ({ ...current, x, y }))); }}>{t('flow.focus')}</button>}
              <ParamFields schema={def.params} values={params} onChange={next => {
                if (next.hold !== params.hold) setRangeMode('');
                setParams(next);
              }} />
              {fixed && <label className="field4">
                <span className="lbl">{t('flow.range')}</span>
                <select className="inp" data-testid="fx-range" value={range?.id ?? ''} onChange={e => setRangeMode(e.target.value)}>
                  {!range && <option disabled value="">{t('flow.range')}</option>}
                  {ranges.map(r => <option key={r.id} value={r.id}>
                    {t(`flow.${r.id}`)} · {fmtClock(r.a,true)} – {fmtClock(r.b,true)}
                  </option>)}
                </select>
              </label>}
              {doc.engine === 'real' && <div className="flow-trial">
                <button className="btn" data-testid="fx-try" disabled={!enabled || unavailable || (!!currentTrial && !currentTrial.path && !currentTrial.error)}
                  onClick={() => void tryEffect()}>{currentTrial && !currentTrial.path && !currentTrial.error ? t('flow.testing') : t('flow.testFx')}</button>
                {currentTrial?.error && <p role="alert">{currentTrial.error}</p>}
                {trialPlayer && (previewHost ? createPortal(trialPlayer, previewHost) : trialPlayer)}
              </div>}
              <div className="row" style={{ marginTop: 8, flexWrap: 'wrap' }}>
                <button className="btn" disabled={!enabled || unavailable} onClick={() => void add('playhead')} data-testid="fx-add-playhead">
                  {range ? t(`flow.${range.id}`) : isJoin && point != null ? t('flow.join', {time: fmtClock(point,true)}) : t('editor.fxAddPlayhead')}
                </button>
                {!fixed && !isJoin && <button className="btn" disabled={!enabled || !sel} onClick={() => void add('sel')}>
                  {t('editor.fxAddSel')}
                </button>}
              </div>
            </div>
          )}
          <div className="field4">
            <span className="lbl">{t('editor.fxOnClip')}</span>
            {!doc.effects.length && <span className="muted">{t('editor.fxNone')}</span>}
            <div className="fxlist">
              {doc.effects.map((e) => (
                <div key={e.id} className="li" onClick={() => setFxSel(e.id)} style={{ cursor: 'pointer', fontWeight: e.id === fxSel ? 500 : 400 }} data-testid="fx-instance">
                  <span className="num faint">{fmtClock(e.start, true)}</span>
                  <span className="sp clamp1">
                    {effectLabel(e.effect, e.label)}
                    {typeof e.params?.text === 'string' && e.params.text ? ` · ${e.params.text}` : ''}
                  </span>
                  <button className="btn ghost sm" onClick={(ev) => (ev.stopPropagation(), void edit([{ op: 'effect_remove', id: e.id }], true))} aria-label={t('editor.fxRemove')}>
                    <Trash2 className="ico" />
                  </button>
                </div>
              ))}
            </div>
            {inst && instDef && (
              <div className="card" style={{ padding: 12 }}>
                <ParamFields schema={instDef.params} values={inst.params} onCommit={(k, v) => void edit([{ op: 'effect_update', id: inst.id, params: { [k]: v } }])} />
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}

function previewGlyph(d: EffectDef) {
  const k = previewKind(d);
  const Icon = { pop: Type, zoom: ZoomIn, slide: PanelRight, bar: GanttChart, glow: Square, flash: Sparkle, pulse: Music, fade: Contrast }[k] ?? Sparkle;
  return <Icon className="ico lg" />;
}

function previewKind(d: EffectDef): string {
  if (/pop|stamp|badge|sticker|overlay/.test(d.id)) return 'pop';
  if (/punch|zoom/.test(d.id)) return 'zoom';
  if (/panel|card|callout|bubble/.test(d.id)) return 'slide';
  if (/progress/.test(d.id)) return 'bar';
  if (/box/.test(d.id)) return 'glow';
  if (/xfade|fade|flash/.test(d.id)) return 'flash';
  if (/sfx|music/.test(d.id)) return 'pulse';
  return 'fade';
}

function ParamFields({
  schema,
  values,
  onChange,
  onCommit,
}: {
  schema: EffectDef['params'];
  values: Record<string, unknown>;
  onChange?: (v: Record<string, unknown>) => void;
  onCommit?: (k: string, v: unknown) => void;
}) {
  const set = (k: string, v: unknown, commit = false) => {
    onChange?.({ ...values, [k]: v });
    if (commit) onCommit?.(k, v);
  };
  const keys = Object.keys(schema).filter((k) => !['x', 'y', 'angle', 'in_dur', 'out_dur', 'arrow_x', 'arrow_y', 'w', 'h', 'width'].includes(k));
  return (
    <div className="col" style={{ gap: 8, marginTop: 8 }}>
      {keys.map((k) => {
        const s = schema[k];
        const v = values[k];
        const label = paramLabel(k, s);
        if (s.enum)
          return (
            <label key={k} className="field4">
              <span className="lbl">{label}</span>
              <select className="inp" value={String(v ?? s.default ?? '')} onChange={(e) => set(k, e.target.value, true)}>
                {s.enum.map((o) => (
                  <option key={o} value={o}>
                    {k === 'transition' ? transitionLabel(o) : k === 'hold' && (o === 'frame' || o === 'return' || o === 'stay') ? t(`flow.${o}`) : o}
                  </option>
                ))}
              </select>
            </label>
          );
        if (s.type === 'number')
          return (
            <label key={k} className="field4">
              <span className="lbl">
                {label} <span className="num">{typeof v === 'number' ? Math.round(v * 100) / 100 : ''}</span>
              </span>
              <input type="range" min={s.minimum ?? 0} max={s.maximum ?? 1} step={((s.maximum ?? 1) - (s.minimum ?? 0)) / 50} value={Number(v ?? s.default ?? 0)} onChange={(e) => set(k, Number(e.target.value))} onMouseUp={(e) => onCommit?.(k, Number((e.target as HTMLInputElement).value))} />
            </label>
          );
        if (s.format === 'color')
          return (
            <label key={k} className="field4">
              <span className="lbl">{label}</span>
              <input type="color" value={typeof v === 'string' && v ? v : '#FFD60A'} onChange={(e) => set(k, e.target.value.toUpperCase(), true)} />
            </label>
          );
        return (
          <label key={k} className="field4">
            <span className="lbl">{label}</span>
            <input className="inp" value={String(v ?? '')} onChange={(e) => set(k, e.target.value)} onBlur={(e) => onCommit?.(k, e.target.value)} lang="zh-CN" data-testid={`fxp-${k}`} />
          </label>
        );
      })}
    </div>
  );
}

/** Her hand edits the AI keeps (engine overrides): each back to the AI version (or removed, when she added it). */
function HandEdits({ doc, edit }: { doc: OutputDoc; edit: (ops: EditOp[], undoToast?: boolean) => Promise<boolean> }) {
  const list = doc.overrides ?? [];
  if (!list.length) return null;
  return (
    <div className="field4" data-testid="hand-edits">
      <span className="lbl">{t('ov.title')}</span>
      <span className="faint" style={{ fontSize: 12 }}>
        {t('ov.lead')}
      </span>
      <div className="oplist">
        {list.map((o) => (
          <div key={o.key} className="li" data-testid="hand-edit">
            <span className="sp clamp1">{o.label ? emsg(o.label) : o.key}</span>
            <button className="btn ghost sm" onClick={() => void edit([{ op: 'override_reset', key: o.key }], true)} data-testid="hand-edit-reset">
              {o.added ? t('ov.remove') : t('ov.reset')}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

function Edits({ doc, onUndoTo }: { doc: OutputDoc; onUndoTo: (k: number) => void }) {
  return (
    <div className="field4" data-testid="edits">
      <span className="lbl">{t('editor.edits')}</span>
      {!doc.steps.length && <span className="muted">{t('editor.noEdits')}</span>}
      <div className="oplist">
        {doc.steps.map((s, k) => (
          <div key={s.id} className="li" data-testid="edit-step">
            <span className="faint num">{k + 1}</span>
            <span className="sp clamp1">{s.describe.map(emsg).join(' · ')}</span>
            {s.by === 'ai' && <Sparkles className="ico faint" />}
            <button className="btn ghost sm" onClick={() => onUndoTo(k)} aria-label={t('c.undo')} data-tip={t('c.undo')}>
              <Undo2 className="ico" />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

function ReviewMarks({item,variant,playing,player}:{item:string; variant:string;playing:boolean;player:{current: PlayerApi|null}}) {
  const {client}=useEngine();
  const [review,setReview]=useState<{at:number;notes:{id:string;at:number;note:string}[]}>();
  const started=useRef(false);
  useEffect(()=>{
    if(!client)return;
    if(playing){started.current=true;return;}
    let active=true;
    const read=(at?:number)=>void client.syncReview(item,variant,at).then(r=>{if(active)setReview(r);}).catch(()=>{});
    read(started.current ? player.current?.time() : undefined);
    started.current=false;
    const timer=setInterval(()=>read(),10000);
    return ()=>{active=false;clearInterval(timer);};
  },[client,item,variant,playing,player]);
  if(!review || (!review.at && !review.notes.length))return null;
  return <div className="row wrap" style={{maxHeight:100,overflow:'auto'}}>
    {review.at>0 && <button className="btn sm" onClick={()=>player.current?.seek(review.at)}>{t('rm.resumeReview')} · {fmtClock(review.at)}</button>}
    {review.notes.map(n=><button key={n.id} className="btn sm" onClick={()=>player.current?.seek(n.at)}>{fmtClock(n.at)} · {n.note}</button>)}
  </div>;
}
