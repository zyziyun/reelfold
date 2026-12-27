import { useLayoutEffect, useRef } from 'react';
import { t } from '../i18n';

type Panel = 'left' | 'right' | 'shelf';

export function ReviewSplit({ panel }: { panel: Panel }) {
  const grip = useRef<HTMLDivElement>(null);
  const shelf = panel === 'shelf';
  const key = 'sr-size-' + panel;
  const dir = panel === 'left' ? 1 : -1;
  useLayoutEffect(() => {
    const handle = grip.current!;
    const box = handle.parentElement!;
    const host = handle.closest<HTMLElement>('.sr-layout')!;
    const stored = Number(localStorage.getItem(key));
    if (stored > 0) host.style.setProperty('--' + key, stored + 'px');
    const observer = new ResizeObserver(() => {
      handle.setAttribute('aria-valuenow', String(shelf ? box.offsetHeight : box.offsetWidth));
    });
    observer.observe(box);
    return () => observer.disconnect();
  }, [key, shelf]);

  const drag = useRef({ origin: 0, size: 0 });
  function size() {
    const box = grip.current!.parentElement!;
    return shelf ? box.offsetHeight : box.offsetWidth;
  }
  function resize(value?: number) {
    const host = grip.current!.closest<HTMLElement>('.sr-layout')!;
    if (value === undefined) {
      host.style.removeProperty('--' + key);
      localStorage.removeItem(key);
    } else {
      host.style.setProperty('--' + key, Math.max(0, value) + 'px');
      localStorage.setItem(key, String(size()));
    }
  }
  return (
    <div
      ref={grip}
      role="separator"
      aria-label={t(labels[panel])}
      title={t('sr.resize')}
      aria-orientation={shelf ? 'horizontal' : 'vertical'}
      aria-valuemin={0}
      aria-valuemax={shelf ? window.innerHeight : window.innerWidth}
      tabIndex={0}
      data-testid={'sr-split-' + panel}
      className={'sr-split sr-split-' + panel}
      onDoubleClick={() => resize()}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        e.currentTarget.setPointerCapture(e.pointerId);
        drag.current = { origin: shelf ? e.clientY : e.clientX, size: size() };
      }}
      onPointerMove={(e) => {
        if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
        resize(drag.current.size + dir * ((shelf ? e.clientY : e.clientX) - drag.current.origin));
      }}
      onKeyDown={(e) => {
        const keys = shelf ? ['ArrowUp', 'ArrowDown'] : ['ArrowLeft', 'ArrowRight'];
        if (e.key === 'Enter') resize();
        else if (keys.includes(e.key)) resize(size() + dir * (keys.indexOf(e.key) ? 16 : -16));
        else return;
        e.preventDefault();
        e.stopPropagation();
      }}
    />
  );
}
const labels = { left: 'sr.leftWidth', right: 'sr.rightWidth', shelf: 'sr.library' } as const;
