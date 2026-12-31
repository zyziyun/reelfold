import { useLayoutEffect, useRef, useState } from 'react';
import { t } from '../../i18n';

// Borrow the preview track. Never stop that track or start a take for a check.
export function MicCheck({ track }: { track: MediaStreamTrack }) {
  const [phase, setPhase] = useState<'idle' | 'recording' | 'playing' | 'ready' | 'failed'>('idle');
  const [left, setLeft] = useState(5);
  const cleanup = useRef<() => void>(() => {});
  const player = useRef<HTMLAudioElement>(null);

  useLayoutEffect(() => () => cleanup.current(), []);
  function clear(failed = false) {
    cleanup.current();
    setPhase(failed ? 'failed' : 'idle');
  }
  function play() {
    const audio = player.current;
    if (!audio) return;
    setPhase('playing');
    void audio.play().catch(e => {
      if (e.name !== 'AbortError' && player.current === audio && audio.hasAttribute('src')) clear(true);
    });
  }
  function start() {
    clear();
    const audio = player.current;
    if (!audio || track.readyState !== 'live') return clear(true);
    try {
      const recorder = new MediaRecorder(new MediaStream([track]));
      const chunks: Blob[] = [];
      let url = '';
      let timer = 0;
      let tick = 0;
      const fail = () => clear(true);
      cleanup.current = () => {
        cleanup.current = () => {};
        window.clearTimeout(timer);
        window.clearInterval(tick);
        track.removeEventListener('ended', fail);
        recorder.ondataavailable = recorder.onstop = recorder.onerror = null;
        if (recorder.state !== 'inactive') recorder.stop();
        audio.pause();
        audio.removeAttribute('src');
        audio.load();
        if (url) URL.revokeObjectURL(url);
      };
      track.addEventListener('ended', fail);
      recorder.onerror = fail;
      recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
      recorder.onstop = () => {
        window.clearInterval(tick);
        if (!chunks.length || track.readyState !== 'live') return fail();
        url = URL.createObjectURL(new Blob(chunks, { type: chunks[0].type }));
        audio.src = url;
        play();
      };
      recorder.start();
      setLeft(5);
      setPhase('recording');
      tick = window.setInterval(() => setLeft(n => Math.max(1, n - 1)), 1000);
      timer = window.setTimeout(() => {
        if (recorder.state === 'recording') recorder.stop();
      }, 5000);
    } catch { clear(true); }
  }
  return <div className="rs-check" data-testid="mic-check">
    <audio ref={player} onEnded={() => setPhase('ready')} onError={e => {
      if (e.currentTarget.hasAttribute('src')) clear(true);
    }} />
    <div className="rs-note" role="status">
      {phase === 'recording' ? (left > 3 ? t('rec.checkQuiet', { n: left - 3 }) : t('rec.checkSpeak', { n: left }))
        : phase === 'playing' ? t('rec.checkPlaying') : phase === 'failed' ? t('rec.checkFailed') : t('rec.checkHint')}
    </div>
    {phase === 'recording' ? <button className="btn sm" type="button" onClick={() => clear()}>{t('rec.checkCancel')}</button>
      : phase === 'playing' ? <button className="btn sm" type="button" onClick={() => {
        player.current?.pause();
        setPhase('ready');
      }}>{t('terms.stop')}</button>
      : <>
        {phase === 'ready' && <button className="btn sm" type="button" onClick={() => {
          if (player.current) player.current.currentTime = 0;
          play();
        }}>{t('rec.checkReplay')}</button>}
        <button className="btn sm" type="button" data-testid="mic-check-start" onClick={start}>{t('rec.checkStart')}</button>
      </>}
  </div>;
}
