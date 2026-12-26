import { useEffect, useRef, useState, type RefObject } from 'react';

export const previewRates = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4];

export function savedPreviewRate() {
  const saved = Number(localStorage.getItem('sr-preview-rate'));
  return previewRates.includes(saved) ? saved : 1;
}

// Wait for keyup before seeking so a hold never skips the first second.
export function useReviewPlayback(video: RefObject<HTMLVideoElement | null>, rate: number, locked: boolean,
  onTap?: (direction: 1 | -1) => void, src?: string) {
  const tapRef = useRef(onTap);
  tapRef.current = onTap;
  const [temporary, setTemporary] = useState<number>();
  useEffect(() => {
    const player = video.current;
    if (!player) return;
    player.playbackRate = rate;
    player.preservesPitch = true;
    if (locked) return;

    let key = '';
    let timer: number | undefined;
    let wasPaused = false;
    function finish(tap = false) {
      if (!key || !player) return;
      const direction = key === 'ArrowRight' ? 1 : -1;
      key = '';
      if (timer !== undefined) {
        window.clearTimeout(timer);
        timer = undefined;
        if (tap) {
          if (tapRef.current) return tapRef.current(direction);
          player.pause();
          player.currentTime = Math.max(0, Math.min(player.duration, player.currentTime + direction));
        }
      } else {
        player.playbackRate = rate;
        if (wasPaused) player.pause();
        setTemporary(undefined);
      }
    }
    const cancel = () => finish();
    // In footage review the focused video has its own native arrow seek. In the
    // editor, let splitters, scrubbers and menus consume keys before the player.
    const capture = !tapRef.current;
    const down = (e: KeyboardEvent) => {
      if (
        (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') ||
        e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.isComposing || e.defaultPrevented ||
        !Number.isFinite(player.duration) || document.querySelector('.scrim, .ctx, .flow-screen-film, dialog[open], [aria-modal="true"]') ||
        (e.target instanceof Element && e.target.closest('input, textarea, select, audio, [contenteditable=true], [role=slider], [role=separator]'))
      ) return;
      e.preventDefault();
      if (capture) e.stopPropagation();
      if (e.repeat || key) return;
      key = e.key;
      timer = window.setTimeout(() => {
        timer = undefined;
        wasPaused = player.paused;
        const scan = key === 'ArrowRight' ? Math.min(16, Math.max(2, rate * 2)) : Math.min(0.5, Math.max(0.25, rate / 2));
        player.playbackRate = scan;
        setTemporary(scan);
        if (wasPaused) void player.play().catch(() => {
          if (key === e.key && timer === undefined) cancel();
        });
      }, 200);
    };
    const up = (e: KeyboardEvent) => {
      if (key !== e.key) return;
      e.preventDefault();
      finish(true);
    };
    window.addEventListener('keydown', down, capture);
    window.addEventListener('keyup', up, true);
    window.addEventListener('blur', cancel);
    document.addEventListener('visibilitychange', cancel);
    document.addEventListener('focusin', cancel);
    player.addEventListener('ended', cancel);
    return () => {
      cancel();
      window.removeEventListener('keydown', down, capture);
      window.removeEventListener('keyup', up, true);
      window.removeEventListener('blur', cancel);
      document.removeEventListener('visibilitychange', cancel);
      document.removeEventListener('focusin', cancel);
      player.removeEventListener('ended', cancel);
    };
  }, [video, rate, locked, src]);
  return temporary;
}
