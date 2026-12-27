// Small building blocks for the v0.4 screens: status pill, thumbnails (hover to scrub), mosaic, skeletons, empty
// states, segmented control. Icons: Lucide only, one size / stroke (CSS .ico).
import { PosterQueue } from '../lib/posterQueue';
import { ArtBand } from '../components/ArtBand';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ChevronRight, ExternalLink, Film, Play } from 'lucide-react';
import { fmtClock, t } from '../i18n';
import { STATUS_KEY, type Status4 } from '../lib/status';

/** vsmedia URL of a file; `v` (a content version, e.g. a render key) goes in the query: a file replaced in place gets
 * a new URL, or Chromium reuses the bytes it cached for the old one (the main process ignores the query). */
export const media = (p: string | null | undefined, v?: string | number | null) => (p ? window.desk.mediaUrl(p) + (v != null && v !== '' ? `?v=${encodeURIComponent(String(v))}` : '') : '');

/** Seconds since ``since`` (epoch s or ms), ticking once a second: "0:42", "3:05". */
export function Elapsed({ since, testId }: { since: number | null | undefined; testId?: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const tm = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(tm);
  }, []);
  if (!since) return null;
  const ms = since < 1e12 ? since * 1000 : since;
  return (
    <span className="tnum" data-testid={testId ?? 'elapsed'}>
      {fmtClock(Math.max(0, (now - ms) / 1000))}
    </span>
  );
}

export function StatusPill({ s, label, testId }: { s: Status4 | null; label?: string; testId?: string }) {
  if (!s) return null;
  return (
    <span className={`st ${s}`} data-testid={testId ?? 'status'} data-status={s}>
      <i className={`dot ${s}`} />
      {label ?? t(STATUS_KEY[s])}
    </span>
  );
}

/** A 3:4 (or given ratio) thumbnail; with `video`, hovering plays it muted and moving the mouse scrubs. */
/** Where a video's still is taken (seconds): 40% in, at most 3 s in for a long one, never its first frame. */
export function posterAt(duration: number): number {
  if (!(duration > 0)) return 0;
  return Math.min(duration * 0.4, 3, Math.max(0, duration - 0.05));
}

const posterQueue = new PosterQueue(3);

type ThumbProps = {
  src?: string | null;
  video?: string | null;
  /** the file's version (mtime, a render key): a file written again in place, or one still being written when it
   * was first shown, loads again instead of keeping a black / broken frame */
  v?: string | number | null;
  ratio?: string;
  dur?: number | null;
  label?: ReactNode;
  play?: boolean;
  className?: string;
  children?: ReactNode;
};

/** Rows with an image or a placeholder need no video state, queue or playback effects. */
export function Thumb(props: ThumbProps) {
  const { src, v, ratio = '3/4', className = '', label, children } = props;
  if (props.video || props.dur || props.play) return <VideoThumb {...props} />;
  const url = media(src, v);
  return (
    <div className={`th ${src ? '' : 'ph-thumb'} ${className}`} style={{ aspectRatio: ratio }}>
      {src ? <StaticThumb key={url} url={url} label={label} /> : label ?? <Film className="ico lg" />}
      {children}
    </div>
  );
}

function StaticThumb({ url, label }: { url: string; label?: ReactNode }) {
  const [failed, setFailed] = useState(false);
  return failed ? label ?? <Film className="ico lg" /> : <img src={url} alt="" loading="lazy" draggable={false} onError={() => setFailed(true)} />;
}

function VideoThumb({
  src,
  video,
  ratio = '3/4',
  dur,
  label,
  play,
  className = '',
  v: ver,
  children,
}: ThumbProps) {
  const v = useRef<HTMLVideoElement | null>(null);
  const [hover, setHover] = useState(false);
  const [broken, setBroken] = useState(false);
  const still = useRef<HTMLCanvasElement>(null);
  const [captured, setCaptured] = useState<string>();
  const [failed, setFailed] = useState(false);
  const key = video ? media(video, ver) : '';
  const fallback = !src || broken;
  const [slot, setSlot] = useState('');
  const pending = !!video && fallback && !failed && captured !== key && !hover;
  useEffect(() => {
    if (!pending) return;
    let timer: number | undefined;
    const release = posterQueue.request(() => {
      setSlot(key);
      // A damaged file cannot block the rest of the library.
      timer = window.setTimeout(() => {
        setFailed(true);
        release();
      }, 12000);
    });
    return () => {
      window.clearTimeout(timer);
      release();
      setSlot('');
    };
  }, [key, pending]);
  const showVideo = !!video && (hover || (pending && slot === key));
  const [ready, setReady] = useState(false);
  const [x, setX] = useState<number | null>(null);
  // a new version of the file: try it again (an image read while it was being written may have failed)
  const identity = JSON.stringify([src, video, ver]);
  const [seen, setSeen] = useState(identity);
  if (seen !== identity) {
    setSeen(identity);
    setBroken(false);
    setReady(false);
    setCaptured(undefined);
    setFailed(false);
  }
  useEffect(() => {
    const el = v.current;
    if (!el) return;
    if (hover) void el.play().catch(() => undefined);
    else {
      el.pause();
      if (el.readyState >= 2 && !el.seeking) el.currentTime = posterAt(el.duration);
      setX(null);
    }
  }, [hover, key, showVideo]);

  // A paused video holds its decoder and full-size frames. Keep one
  // downscaled still while idle and recreate the player on hover.
  const snapshot = (el: HTMLVideoElement) => {
    const canvas = still.current;
    if (!canvas || !fallback || hover || !el.videoWidth || !el.videoHeight || el.readyState < 2) return;
    const scale = Math.min(1, 320 / Math.max(el.videoWidth, el.videoHeight));
    canvas.width = Math.max(1, Math.round(el.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(el.videoHeight * scale));
    const ctx = canvas.getContext('2d');
    if (!ctx) return setFailed(true);
    try {
      ctx.drawImage(el, 0, 0, canvas.width, canvas.height);
    } catch {
      setFailed(true);
      return;
    }
    setCaptured(key);
    el.removeAttribute('src');
    el.load();
  };
  const onMove = (e: React.MouseEvent) => {
    const el = v.current;
    if (!el || !el.duration) return;
    const r = e.currentTarget.getBoundingClientRect();
    const f = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
    setX(f);
    el.currentTime = f * el.duration;
  };
  return (
    <div
      className={`th ${!src && !video ? 'ph-thumb' : ''} ${className}`}
      style={{ aspectRatio: ratio }}
      onMouseEnter={() => video && setHover(true)}
      onMouseLeave={() => { setHover(false); setX(null); setReady(false); }}
      onMouseMove={video ? onMove : undefined}
    >
      {src && !broken ? <img key={String(ver ?? '')} src={media(src, ver)} alt="" loading="lazy" draggable={false} onError={() => setBroken(true)} /> : !video ? label ?? <Film className="ico lg" /> : null}
      {video && failed && !hover && <Film className="ico lg" />}
      {video && fallback && (
        <canvas ref={still} aria-hidden="true" style={{ width: '100%', height: '100%', objectFit: 'cover', display: captured === key ? 'block' : 'none' }} />
      )}
      {showVideo && (
        <video
          ref={v}
          key={key}
          className={`hov ${ready ? 'ready' : ''}`}
          style={fallback && captured !== key ? { opacity: 1, position: 'static' } : undefined}
          src={key}
          muted
          playsInline
          loop
          preload="metadata"
          onError={() => { if (!hover && fallback) setFailed(true); }}
          // a still of the video, not its first frame (black at a fade-in): a frame well inside it
          onLoadedMetadata={(e) => {
            const el = e.currentTarget;
            if (!hover && el.duration > 0 && Number.isFinite(el.duration)) el.currentTime = posterAt(el.duration);
          }}
          onSeeked={(e) => snapshot(e.currentTarget)}
          onLoadedData={(e) => {
            setReady(true);
            if (!e.currentTarget.seeking && e.currentTarget.currentTime >= posterAt(e.currentTarget.duration)) snapshot(e.currentTarget);
          }}
        />
      )}
      {x !== null && <i className="scrubline" style={{ width: `${x * 100}%` }} />}
      {dur ? <span className="dur num">{fmtClock(dur)}</span> : null}
      {play && (
        <span className="play">
          <i>
            <Play className="ico" />
          </i>
        </span>
      )}
      {children}
    </div>
  );
}

/** A clip's cover that opens the clip's own page (player + editor); a click on it never reaches the card around it
 * (a publish card opens its drawer, a queue row is dragged or picked). */
export function ClipThumbLink({ href, src, ratio = '3/4', label, testId = 'open-clip' }: { href: string; src?: string | null; ratio?: string; label: string; testId?: string }) {
  return (
    <a className="clip-open" href={href} onClick={(e) => e.stopPropagation()} draggable={false} aria-label={label} title={label} data-testid={testId}>
      <Thumb src={src} ratio={ratio} play />
    </a>
  );
}

/** A posted clip's live page, when Reelfold knows it (opened in her browser). */
export function PostLink({ url }: { url?: string | null }) {
  if (!url || !/^https?:\/\//.test(url)) return null;
  return (
    <button className="btn ghost sm" onClick={(e) => (e.stopPropagation(), void window.desk.openExternal(url))} data-testid="post-link" title={url}>
      <ExternalLink className="ico" />
      {t('pub.viewPost')}
    </button>
  );
}

export function Mosaic({ srcs, cells, ratio = '3/4' }: { srcs: (string | null)[]; cells?: ('rendering' | 'queued' | null)[]; ratio?: string }) {
  const four = [0, 1, 2, 3].map((i) => srcs[i] ?? null);
  return (
    <div className="mosaic" style={{ aspectRatio: ratio }}>
      {four.map((s, i) =>
        s ? (
          <img key={i} src={media(s)} alt="" loading="lazy" draggable={false} />
        ) : (
          <div key={i} className="ph-thumb">
            {cells?.[i] === 'rendering' ? t('projects.rendering') : cells?.[i] === 'queued' ? t('projects.queued') : ''}
          </div>
        ),
      )}
    </div>
  );
}

export function Sk({ w = '100%', h = 16, r }: { w?: number | string; h?: number | string; r?: number }) {
  return <div className="sk" style={{ width: w, height: h, borderRadius: r }} aria-hidden />;
}

export function SkGrid({ n = 8, ratio = '3/4' }: { n?: number; ratio?: string }) {
  return (
    <div className="pgrid" aria-busy="true" aria-label={t('c.loading')}>
      {Array.from({ length: n }, (_, i) => (
        <div key={i} className="col" style={{ padding: 8 }}>
          <div className="sk" style={{ aspectRatio: ratio }} />
          <Sk w="70%" />
          <Sk w="40%" h={12} />
        </div>
      ))}
    </div>
  );
}

export function Empty({ title, hint, action }: { title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="empty" data-testid="empty">
      <ArtBand className="fill" testId="empty-art" />
      <b>{title}</b>
      {hint && <span className="muted">{hint}</span>}
      {action}
    </div>
  );
}

export function Seg<T extends string>({ value, options, onChange, testId }: { value: T; options: { v: T; label: string }[]; onChange: (v: T) => void; testId?: string }) {
  return (
    <div className="seg" role="tablist" data-testid={testId}>
      {options.map((o) => (
        <button key={o.v} role="tab" aria-selected={o.v === value} className={o.v === value ? 'on' : ''} onClick={() => onChange(o.v)} data-v={o.v}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function More({ summary, children, testId }: { summary: string; children: ReactNode; testId?: string }) {
  return (
    <details className="more" data-testid={testId}>
      <summary>
        <ChevronRight className="ico" />
        {summary}
      </summary>
      {children}
    </details>
  );
}

/** Ratio of a clip file for thumbnails ("9:16" -> "9/16"). */
export function ratioOf(aspect?: string | null): string {
  if (!aspect || !/^\d+:\d+$/.test(aspect)) return '3/4';
  return aspect.replace(':', '/');
}
