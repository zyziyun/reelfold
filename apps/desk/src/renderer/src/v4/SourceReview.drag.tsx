import { useRef, type PointerEvent, type ReactNode } from 'react';
import { t } from '../i18n';
import type { SourceNote } from '../../../shared/sourceReview';

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

export function LevelGrip({ value, change }: { value: number; change: (n: number) => void }) {
  const origin = useRef({ x: 0, angle: 0 });
  function update(n: number) {
    change(clamp(Math.round(n * 10) / 10, -15, 15));
  }
  return (
    <div
      className="sr-guides"
      role="slider"
      tabIndex={0}
      data-testid="sr-roll"
      aria-label={t('sr.roll')}
      aria-valuenow={value}
      aria-valuemin={-15}
      aria-valuemax={15}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        origin.current = { x: e.clientX, angle: value };
        change(value);
      }}
      onPointerMove={(e) => {
        if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
        update(origin.current.angle + (e.clientX - origin.current.x) / (e.shiftKey ? 40 : 10));
      }}
      onDoubleClick={() => update(0)}
      onKeyDown={(e) => {
        if (e.key === 'Home') update(0);
        else if (['ArrowLeft', 'ArrowRight'].includes(e.key)) update(value + (e.key === 'ArrowLeft' ? -0.1 : 0.1));
        else return;
        e.stopPropagation();
        e.preventDefault();
      }}
    >
      <span>{t('sr.roll')} · {value.toFixed(1)}°</span>
    </div>
  );
}

type Note = Partial<SourceNote>;
type Part = 'start' | 'end' | 'move' | 'seek';

export function ReviewTimeline({ duration, fps, time, selection, seek, change, children }: {
  duration: number;
  fps: number;
  time: number;
  selection?: Note;
  seek: (at: number) => void;
  change: (patch: Note) => void;
  children: ReactNode;
}) {
  const drag = useRef<{ part: Part; at: number; start: number; end?: number } | null>(null);
  const position = (n: number) => clamp(100 * n / duration, 0, 100) + '%';
  const point = selection?.end == null;
  const start = selection?.start ?? 0;
  const end = selection?.end ?? start;
  const frame = (n: number) => Math.round(n * fps) / fps;
  function location(e: PointerEvent<HTMLDivElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    return ((e.clientX - rect.left) * duration) / rect.width;
  }
  function move(e: PointerEvent<HTMLDivElement>) {
    if (!drag.current || !e.currentTarget.hasPointerCapture(e.pointerId)) return;
    const d = drag.current;
    const at = location(e);
    if (d.part === 'seek') return seek(clamp(frame(at), 0, duration));
    const delta = frame(at - d.at);
    const length = (d.end ?? d.start) - d.start;
    const minimum = ['cut', 'brightness', 'highlights', 'crop', 'smooth'].includes(selection?.op ?? '') ? 1 / fps : 0.1;
    const patch: Note = { scope: 'point' };
    if (d.part === 'start') patch.start = clamp(d.start + delta, 0, Math.max(0, (d.end ?? duration) - minimum));
    else if (d.part === 'end') patch.end = clamp((d.end ?? duration) + delta, Math.min(duration, d.start + minimum), duration);
    else {
      patch.start = clamp(d.start + delta, 0, duration - length);
      if (d.end != null) patch.end = Math.min(duration, patch.start + length);
    }
    const target = d.part === 'end' ? patch.end! : patch.start!;
    change({ ...patch, at: target });
    seek(target);
  }
  return (
    <div
      className="sr-timeline"
      data-testid="sr-timeline"
      data-selection={!!selection}
      onPointerDown={(e) => {
        if (e.button !== 0 || (e.target as HTMLElement).closest('button')) return;
        const part = (e.target as HTMLElement).closest<HTMLElement>('[data-part]')?.dataset.part as Part | undefined;
        e.currentTarget.setPointerCapture(e.pointerId);
        drag.current = { part: part ?? 'seek', at: location(e), start, end: selection?.end };
        if (!part || part === 'seek') seek(clamp(frame(location(e)), 0, duration));
      }}
      onPointerMove={move}
      onLostPointerCapture={() => { drag.current = null; }}
    >
      {children}
      {selection && (
        <span
          className="sr-selection"
          data-testid="sr-move"
          data-part="move"
          title={t('sr.moveRange')}
          style={{ left: position(start), width: position(end - start) }}
        >
          {!point && (['start', 'end'] as const).map((part) => (
            <b key={part} data-part={part} title={t(part === 'start' ? 'sr.start' : 'sr.end')} data-testid={'sr-grip-' + part} />
          ))}
        </span>
      )}
      <i data-part="seek" data-testid="sr-head" style={{ left: position(time) }} />
    </div>
  );
}
