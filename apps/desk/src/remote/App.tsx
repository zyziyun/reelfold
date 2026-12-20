// The phone web app: projects with live progress, Needs you (approve / don't), a project's finished videos with a
// small preview, Stop / Try again. Everything goes through the desktop (client.ts); nothing runs on the phone.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import type { HistoryItem } from '../shared/v02';
import type { InboxItem } from '../shared/v04';
import { has, setLang, t, tk } from '../renderer/src/i18n';
import { liveLine, liveMeta } from '../renderer/src/lib/liveStatus';
import { bucket } from '../renderer/src/lib/status';
import { applyTheme } from '../renderer/src/theme/tokens';
import type { RemoteClient } from './client';

type Bucket = ReturnType<typeof bucket>;
interface ClipRow {
  edited_stale?: boolean;
  id: string;
  title?: string | null;
  state?: string;
  cover?: string | null;
  cover_v?: string | number | null;
  files?: { v?: string | number | null; path: string; aspect?: string; platforms?: string[]; duration?: number | null }[];
}

function usePhase(c: RemoteClient) {
  return useSyncExternalStore(
    (f) => c.subscribe(f),
    () => `${c.phase}|${c.desk?.name ?? ''}|${c.desk?.lang ?? ''}|${c.desk?.accent ?? ''}`,
  );
}

/** The kinds a phone answers with one tap: the step's own default (what the AI / the rules chose, the desk's main
 * button); "Don't" only for a list of edits, where it keeps every one of them out. */
export function phoneAnswer(x: InboxItem): { approve: boolean; reject: boolean } {
  if (x.failure || x.href || x.author || x.no_key || x.kind === 'take-selection' || x.kind === 'needs' || x.kind === 'failed') return { approve: false, reject: false };
  if (x.kind === 'review' && x.source !== 'engine') return { approve: false, reject: false };
  return { approve: true, reject: (x.kind === 'confirm' || x.kind === 'filler-confirm') && (x.options ?? []).length > 0 };
}

function inboxTitle(x: InboxItem): string {
  if (x.code && has(x.code)) return tk(x.code, x.params);
  if (x.kind && has(`checkpoint.${x.kind}`)) return tk(`checkpoint.${x.kind}`);
  return x.text ?? t('inbox.checkpoint');
}

function stateWord(b: Bucket, live?: HistoryItem['live']): string {
  if (b === 'running') return t('rm.state.running');
  if (b === 'you') return t('rm.state.needs');
  if (b === 'done') return t('rm.state.ready');
  if (b === 'failed') return t('rm.state.failed');
  return live?.state === 'stopped' ? t('rm.state.stopped') : t('rm.state.idle');
}

function Pill({ b, live }: { b: Bucket; live?: HistoryItem['live'] }) {
  return (
    <span className={`rm-pill ${b}`} data-testid="rm-state" data-bucket={b}>
      {stateWord(b, live)}
    </span>
  );
}

function Progress({ live }: { live: HistoryItem['live'] }) {
  const l = liveLine(live);
  if (!l) return null;
  return (
    <div className="rm-prog">
      {l.pct != null && (
        <div className="rm-bar" role="progressbar" aria-valuenow={l.pct} aria-valuemin={0} aria-valuemax={100}>
          <i style={{ width: `${l.pct}%` }} />
        </div>
      )}
      <div className="rm-sub">{l.stale ? liveMeta(l) : [l.message || l.stage, l.pct != null ? `${l.pct}%` : ''].filter(Boolean).join(' · ')}</div>
    </div>
  );
}

// ----------------------------------------------------------------------------------------------- screens

function Gate({ title, body, busy }: { title: string; body?: string; busy?: boolean }) {
  return (
    <div className="rm-gate" data-testid="rm-gate">
      {busy && <div className="rm-spin" aria-hidden />}
      <h1>{title}</h1>
      {body && <p>{body}</p>}
    </div>
  );
}

function Cover({ c, item, clip }: { c: RemoteClient; item: string; clip: ClipRow }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!clip.cover) return;
    let u: string | null = null;
    let dead = false;
    c.file(item, clip.id, 'cover')
      .then((b) => {
        if (dead) return;
        u = URL.createObjectURL(b);
        setUrl(u);
      })
      .catch(() => undefined);
    return () => {
      dead = true;
      if (u) URL.revokeObjectURL(u);
    };
  }, [c, item, clip.id, clip.cover]);
  return url ? <img src={url} alt="" /> : <div className="rm-cover-ph" />;
}

type Review = {at:number;notes:{id:string;at:number;note:string}[]};
const syncing = new Set<string>();
async function syncNotes(c:RemoteClient) {
  if (!navigator.onLine || !c.reviewPrefix || c.phase !== 'online' || !c.desk?.reviews) return;
  for (const k of Object.keys(localStorage).filter(k=>k.startsWith(c.reviewPrefix))) {
    if (syncing.has(k)) continue;
    syncing.add(k);
    try {
      const {item,body} = JSON.parse(localStorage.getItem(k) ?? '{}');
      if (!c.reviewPrefix || !k.startsWith(c.reviewPrefix)) return;
      await c.req('POST','/api/review/'+item,body);
      localStorage.removeItem(k);
      window.dispatchEvent(new Event('review-synced'));
    } catch { return; } finally { syncing.delete(k); }
  }
}

function ClipCard({ c, item, clip }: { c: RemoteClient; item: string; clip: ClipRow }) {
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const [index, setIndex] = useState(0);
  const file = clip.files?.[index];
  const player = useRef<HTMLVideoElement>(null);
  const variant = JSON.stringify([clip.id,file?.path,file?.v]);
  const [note, setNote] = useState('');
  const [review,setReview] = useState<Review>();
  const [waiting,setWaiting] = useState(false);
  const endpoint = '/api/review/'+item;
  const enabled = c.desk?.reviews;
  useEffect(()=>{
    let current=true;
    setReview(undefined);
    const load=()=>{
      if (!enabled) return;
      setWaiting(Object.keys(localStorage).some(k=>k.startsWith(c.reviewPrefix) && localStorage.getItem(k)?.includes(JSON.stringify(variant))));
      void c.req<Review>('POST',endpoint,{variant}).then(r=>{if(current)setReview(r);}).catch(()=>{});
    };
    load();
    window.addEventListener('review-synced',load);
    return ()=>{current=false; window.removeEventListener('review-synced',load);};
  },[c,enabled,variant,endpoint]);
  const saveNote=()=>{
    if (!c.reviewPrefix || !note.trim() || !player.current) return;
    const body={variant,note:note.trim(),id:crypto.randomUUID(),at:player.current.currentTime};
    localStorage.setItem(c.reviewPrefix+body.id,JSON.stringify({item,body}));
    setWaiting(true);setNote('');void syncNotes(c);
  };
  const [video, setVideo] = useState<string | null>(null);
  const [state, setState] = useState<'idle' | 'loading' | 'failed' | 'limit'>('idle');
  useEffect(() => () => void (video && URL.revokeObjectURL(video)), [video]);
  const play = async () => {
    setState('loading');
    try {
      const b = await c.file(item, clip.id, 'preview', c.desk?.variants && file ? JSON.stringify([file.path,file.v]) : undefined);
      if (!alive.current) return;
      setVideo(URL.createObjectURL(b));
      setState('idle');
    } catch (e) {
      setState((e as Error).message === 'daily-limit' ? 'limit' : 'failed');
    }
  };
  const vertical = file?.aspect === '9:16';
  const platforms = [...new Set(file?.platforms ?? [])];
  return (
    <div className="rm-clip" data-testid="rm-clip">
      <div className={`rm-media ${vertical ? 'v' : ''}`}>
        {video ? <video key={variant} ref={player} src={video}
          onLoadedMetadata={e=>{if(review && review.at < e.currentTarget.duration-.25) e.currentTarget.currentTime=review.at;}}
          onPause={e=>{if(enabled && e.currentTarget.readyState) void c.req('POST',endpoint,{variant,at:e.currentTarget.currentTime}).catch(()=>{});}}
          controls autoPlay playsInline data-testid="rm-video" /> : <Cover c={c} item={item} clip={clip} />}
        {!video && (
          <button className="rm-play" onClick={() => void play()} disabled={state === 'loading'} aria-label={t('rm.play')} data-testid="rm-play">
            {state === 'loading' ? <span className="rm-spin sm" /> : '▶'}
          </button>
        )}
      </div>
      <div className="rm-clip-text">
        <div className="rm-clip-title">{clip.title || clip.id}</div>
        {enabled && video && <div>
          <input data-testid="review-note" className="rm-btn" maxLength={500} placeholder={t('rm.note')} value={note} onFocus={()=>player.current?.pause()} onChange={e=>setNote(e.target.value)}/>
          <button className="rm-btn" disabled={!note.trim()} onClick={saveNote} data-testid="review-save">{t('rm.saveNote')}</button>
          {waiting && <span role="status">{t('rm.unsent')}</span>}
          {review?.notes.map(n=><button key={n.id} className="rm-btn" onClick={()=>{if(player.current)player.current.currentTime=n.at;}}>{n.at.toFixed(1)}s · {n.note}</button>)}
        </div>}
        {c.desk?.variants && (clip.files?.length ?? 0)>1 && <select className="rm-btn" aria-label={t('rm.play')} data-testid="rm-versions" disabled={state==='loading'} value={index} onChange={e=>{setIndex(+e.target.value); setVideo(null); setState('idle');}}>
          {clip.files?.map((f,n)=><option key={n} value={n}>{[n+1,f.aspect,f.platforms?.join(', ')].filter(Boolean).join(' · ')}</option>)}
        </select>}
        {(file?.duration ?? 0)>180 && <span className="rm-sub">{t('rm.shortPreview')}</span>}
        {platforms.length > 0 && <div className="rm-sub">{platforms.slice(0, 4).join(' · ')}</div>}
        {state === 'loading' && <div className="rm-sub">{t('rm.loadingPreview')}</div>}
        {state === 'failed' && <div className="rm-sub err">{t('rm.previewFailed')}</div>}
        {state === 'limit' && <div className="rm-sub err">{t('rm.limit')}</div>}
      </div>
    </div>
  );
}

function previewKey(clip: ClipRow) {
  return JSON.stringify([clip.id, clip.cover, clip.cover_v, clip.files]);
}

function reviewIds(x: InboxItem) {
  const ids = x.jobs?.length ? x.jobs : (x.options ?? []).map(o => o.clip_id);
  return [...new Set([x.clip?.id, ...ids].filter((id): id is string => !!id))];
}

function reviewKey(x: InboxItem) {
  return JSON.stringify([x.key, x.project.id, x.kind, x.at, x.options, reviewIds(x)]);
}

function ReviewPreview({c, x}: {c: RemoteClient; x: InboxItem}) {
  const [clips, setClips] = useState<ClipRow[] | null>(null);
  const item = x.project.id;
  const ids = JSON.stringify(reviewIds(x));
  useEffect(() => {
    if (!item) return;
    let current = true;
    let revision = 0;
    const wanted = new Set<string>(JSON.parse(ids));
    const refresh = () => {
      const rev = ++revision;
      void c.req<{ clips: ClipRow[] }>('GET', '/api/outputs/' + item).then(r => {
        if (current && rev === revision) setClips(r.clips.filter(row => wanted.has(row.id) && !row.edited_stale && row.files?.length));
      }).catch(() => { if (current && rev === revision) setClips([]); });
    };
    refresh();
    const stop = c.onEvent(type => {
      if (type === 'output-edit' || type === 'output-render' || type === 'run-exit') refresh();
    });
    return () => { current = false; stop(); };
  }, [c, item, ids]);
  if (!item || !clips?.length) return <p className="rm-sub">{clips === null ? t('rm.loadingPreview') : t('rm.noClips')}</p>;
  return <>{clips.map(clip => <ClipCard key={previewKey(clip)} c={c} item={item} clip={clip} />)}</>;
}

function ProjectPage({ c, item, onBack, hasDecision }: { c: RemoteClient; item: HistoryItem; onBack: () => void; hasDecision: boolean }) {
  const [clips, setClips] = useState<ClipRow[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const revision = useRef(0);
  const load = useCallback(() => {
    const rev = ++revision.current;
    c.req<{ clips: ClipRow[] }>('GET', `/api/outputs/${item.id}`)
      .then((r) => { if (revision.current === rev) setClips((r.clips ?? []).filter((x) => !x.edited_stale && (x.files ?? []).length > 0)); })
      .catch(() => { if (revision.current === rev) setClips([]); });
  }, [c, item.id]);
  useEffect(load, [load]);
  useEffect(() => c.onEvent((type) => (type === 'run-exit' || type === 'output-render' || type === 'output-edit') && load()), [c, load]);
  const b = bucket(item, hasDecision);
  const act = async (verb: 'stop' | 'resume') => {
    if (verb === 'stop' && !window.confirm(t('rm.stopAsk', { name: item.name }))) return;
    setBusy(true);
    setErr(null);
    try {
      await c.req('POST', `/api/history/item/${item.id}/${verb}`);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const canStop = b === 'running';
  const canResume = item.kind === 'project' && (b === 'failed' || item.live?.state === 'stopped' || item.live?.state === 'interrupted');
  return (
    <div className="rm-page" data-testid="rm-project">
      <button className="rm-back" onClick={onBack} data-testid="rm-back">
        ‹ {t('rm.back')}
      </button>
      <h1 className="rm-h1">{item.name}</h1>
      <div className="rm-row">
        <Pill b={b} live={item.live} />
      </div>
      <Progress live={item.live} />
      {(canStop || canResume) && (
        <div className="rm-actions">
          {canStop && (
            <button className="rm-btn danger" disabled={busy} onClick={() => void act('stop')} data-testid="rm-stop">
              {t('rm.stop')}
            </button>
          )}
          {canResume && (
            <button className="rm-btn primary" disabled={busy} onClick={() => void act('resume')} data-testid="rm-resume">
              {t('rm.resume')}
            </button>
          )}
        </div>
      )}
      {err && <p className="rm-sub err">{t('rm.error', { msg: err })}</p>}
      <h2 className="rm-h2">{t('rm.clips')}</h2>
      {clips === null ? <div className="rm-spin" /> : clips.length === 0 ? <p className="rm-empty">{t('rm.noClips')}</p> : clips.map((x) => <ClipCard key={previewKey(x)} c={c} item={item.id} clip={x} />)}
    </div>
  );
}

function InboxCard({ c, x, onDone }: { c: RemoteClient; x: InboxItem; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const can = phoneAnswer(x);
  const [preview, setPreview] = useState(false);
  const answer = async (yes: boolean) => {
    setBusy(true);
    setErr(null);
    try {
      const latest = await c.req<{items:InboxItem[]}>('GET','/api/inbox');
      const active = latest.items.find(row=>row.key === x.key && !row.archived);
      if (!active || reviewKey(active) !== reviewKey(x)) {
        onDone();
        throw new Error(t('rm.changed'));
      }
      const keep = (x.options ?? []).map((o) => o.id);
      await c.req('POST', '/api/inbox/answer', yes ? { keys: [x.key] } : { keys: [x.key], answer: { approve: [], keep } });
      setDone(true);
      onDone();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const undo = async () => {
    setBusy(true);
    try {
      await c.req('POST', '/api/inbox/undo', { keys: [x.key] });
      setDone(false);
      onDone();
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="rm-card" data-testid="rm-inbox-item" data-kind={x.kind} data-key={x.key}>
      <div className="rm-card-title">{inboxTitle(x)}</div>
      <div className="rm-sub">{[x.project.name, x.clip?.title].filter(Boolean).join(' · ')}</div>
      {!done && x.project.id && reviewIds(x).length > 0 && (
        <details onToggle={e=>setPreview(e.currentTarget.open)}>
          <summary>{t('rm.play')}</summary>
          {preview && <ReviewPreview c={c} x={x} />}
        </details>
      )}
      {done ? (
        <div className="rm-actions">
          <span className="rm-sub">{t('rm.answered')}</span>
          <button className="rm-btn ghost" disabled={busy} onClick={() => void undo()}>
            {t('rm.undo')}
          </button>
        </div>
      ) : can.approve ? (
        <div className="rm-actions">
          {can.reject && (
            <button className="rm-btn" disabled={busy} onClick={() => void answer(false)} data-testid="rm-reject">
              {t('rm.reject')}
            </button>
          )}
          <button className="rm-btn primary" disabled={busy} onClick={() => void answer(true)} data-testid="rm-approve">
            {t('rm.approve')}
          </button>
        </div>
      ) : (
        <p className="rm-sub">{t('rm.openOnComputer')}</p>
      )}
      {err && <p className="rm-sub err">{t('rm.error', { msg: err })}</p>}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------- app

export function App({ c }: { c: RemoteClient }) {
  usePhase(c);
  useEffect(()=>{
    if(!c.desk?.reviews || c.phase!=='online') return;
    void syncNotes(c);
    const timer=setInterval(()=>void syncNotes(c),10000);
    return ()=>clearInterval(timer);
  },[c,c.phase,c.desk]);
  const [tab, setTab] = useState<'projects' | 'inbox'>('projects');
  const [items, setItems] = useState<HistoryItem[] | null>(null);
  const [inbox, setInbox] = useState<InboxItem[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const loading = useRef(false);
  const again = useRef(false);

  useEffect(() => {
    if (c.desk) setLang(c.desk.lang);
    applyTheme('notebook-light', document.documentElement, c.desk?.accent === 'red' ? 'red' : 'teal');
  }, [c.desk]);

  const load = useCallback(async () => {
    if (c.phase !== 'online') return;
    if (loading.current) { again.current = true; return; }
    loading.current = true;
    try {
      const [h, i] = await Promise.all([c.req<{ items: HistoryItem[] }>('GET', '/api/history'), c.req<{ items: InboxItem[] }>('GET', '/api/inbox')]);
      setItems((h.items ?? []).filter((x) => !x.archived));
      setInbox((i.items ?? []).filter((x) => !x.archived));
    } catch {
      /* offline meanwhile: the phase screen says so */
    } finally {
      loading.current = false;
      if (again.current) { again.current = false; void load(); }
    }
  }, [c]);

  useEffect(() => {
    if (c.phase === 'online') void load();
  }, [c.phase, load]);
  useEffect(() => c.onEvent(() => void load()), [c, load]);
  useEffect(() => {
    // a run's progress moves without events between steps: refresh while the page is in front
    const id = setInterval(() => document.visibilityState === 'visible' && void load(), 5000);
    const vis = () => {
      if (document.visibilityState === 'visible') {
        c.wake();
        void load();
      }
    };
    document.addEventListener('visibilitychange', vis);
    return () => {
      clearInterval(id);
      document.removeEventListener('visibilitychange', vis);
    };
  }, [c, load]);

  if (c.phase === 'unpaired') return <Gate title={t('rm.notPaired')} body={t('rm.notPairedHint')} />;
  if (c.phase === 'pairing') return <Gate title={t('rm.pairing')} busy />;
  if (c.phase === 'pairFailed') return <Gate title={t('rm.pairFailed')} />;
  if (c.phase === 'removed') return <Gate title={t('rm.removed')} />;
  if (c.phase === 'offline' && !items) return <Gate title={t('rm.offline')} body={t('rm.offlineHint')} />;
  if (c.phase === 'connecting' && !items) return <Gate title={t('rm.connecting')} busy />;

  const decided = new Set(inbox.map((x) => x.project.id).filter(Boolean) as string[]);
  const cur = open ? items?.find((x) => x.id === open) : null;
  const order: Record<Bucket, number> = { you: 0, running: 1, failed: 2, done: 3, other: 4 };
  const list = [...(items ?? [])].sort((a, b) => order[bucket(a, decided.has(a.id))] - order[bucket(b, decided.has(b.id))] || (b.updated ?? 0) - (a.updated ?? 0));

  return (
    <div className="rm" data-testid="rm-app" data-phase={c.phase}>
      <header className="rm-hd">
        <div>
          <div className="rm-brand">{t('rm.title')}</div>
          {c.desk && <div className="rm-sub">{t('rm.from', { name: c.desk.name })}</div>}
        </div>
        <span className={`rm-dot ${c.phase === 'online' ? 'ok' : 'warn'}`} aria-hidden />
      </header>
      {cur ? (
        <ProjectPage key={cur.id} c={c} item={cur} hasDecision={decided.has(cur.id)} onBack={() => setOpen(null)} />
      ) : (
        <>
          <nav className="rm-tabs" role="tablist">
            <button role="tab" aria-selected={tab === 'projects'} className={tab === 'projects' ? 'on' : ''} onClick={() => setTab('projects')} data-testid="rm-tab-projects">
              {t('rm.tab.projects')}
            </button>
            <button role="tab" aria-selected={tab === 'inbox'} className={tab === 'inbox' ? 'on' : ''} onClick={() => setTab('inbox')} data-testid="rm-tab-inbox">
              {t('rm.tab.inbox')}
              {inbox.length > 0 && <span className="rm-badge">{inbox.length}</span>}
            </button>
          </nav>
          {tab === 'projects' ? (
            <div className="rm-list" data-testid="rm-projects">
              {list.length === 0 && <p className="rm-empty">{t('rm.noProjects')}</p>}
              {list.map((x) => (
                <button key={x.id} className="rm-card rm-proj" onClick={() => setOpen(x.id)} data-testid="rm-project-row" data-id={x.id}>
                  <div className="rm-row between">
                    <div className="rm-card-title">{x.name}</div>
                    <Pill b={bucket(x, decided.has(x.id))} live={x.live} />
                  </div>
                  <Progress live={x.live} />
                </button>
              ))}
            </div>
          ) : (
            <div className="rm-list" data-testid="rm-inbox">
              {inbox.length === 0 && <p className="rm-empty">{t('rm.noInbox')}</p>}
              {inbox.map((x) => (
                <InboxCard key={reviewKey(x)} c={c} x={x} onDone={() => void load()} />
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
