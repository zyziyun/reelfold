import { useEffect, useRef, useState } from 'react';
import { Mic, Square } from 'lucide-react';
import { fmtClock, t } from '../../i18n';
import { useEngine } from '../../lib/engine';
import { media } from '../../v4/kit';
import { errText } from '../../v4/msg';
import { recordingQueue } from '../record/recordingQueue';
import { recorderLifecycle } from '../record/recorderLifecycle';

interface VoiceCapture {
  stream: MediaStream;
  session: string;
  dir: string;
  t0: number;
  writer: ReturnType<typeof recordingQueue>;
  stop: () => Promise<void>;
  seq: number;
  secs?: number;
  finished?: Promise<void>;
}

function stopVoice(a: VoiceCapture): Promise<void> {
  a.secs ??= (performance.now() - a.t0) / 1000;
  const stopped = a.stop();
  a.stream.getTracks().forEach((track) => track.stop());
  return stopped;
}

/** Share the camera recorder's final-event and retained-chunk guarantees. */
function finishVoice(a: VoiceCapture): Promise<void> {
  if (a.finished) return a.finished;
  a.finished = (async () => {
    await stopVoice(a);
    await a.writer.flush();
    await window.desk.rec.end(a.session, a.secs!);
  })().catch((error) => {
    a.finished = undefined;
    throw error;
  });
  return a.finished;
}

/** A voice input tool, not an agent prompt: plain local transcription returns to the editable note field. */
export function VoiceNote({
  id,
  onText,
  onStart,
  onCapture,
  onRecorded,
  disabled,
}: {
  onRecorded?: (dir: string) => Promise<boolean>;
  onCapture?: (busy: boolean) => void;
  id: string | null;
  onText?: (text: string, audio: string) => void;
  onStart: () => void;
  disabled: boolean;
}) {
  const { client } = useEngine();
  const active = useRef<VoiceCapture | null>(null);
  const mounted = useRef(true);
  const opening = useRef<MediaStream | null>(null);
  const [state, setState] = useState<'idle' | 'opening' | 'recording' | 'busy' | 'save-error'>('idle');
  const review = id === null;
  const press = useRef<{ id: number; since: number } | null>(null);
  const cancelled = useRef(false);
  const [held, setHeld] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [denied, setDenied] = useState(false);
  const saved = useRef<string | null>(null);
  const [audio, setAudio] = useState<string | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      opening.current?.getTracks().forEach((track) => track.stop());
      opening.current = null;
      const a = active.current;
      active.current = null;
      if (a) void finishVoice(a).catch(() => undefined);
    };
  }, []);
  useEffect(() => {
    onCapture?.(state !== 'idle');
  }, [state, onCapture]);
  useEffect(() => {
    if (!review || state !== 'recording') return;
    const start = active.current!.t0;
    const timer = window.setInterval(() => {
      setElapsed(Math.floor((performance.now() - start) / 1000));
      if (press.current && performance.now() - press.current.since >= 350) setHeld(true);
    }, 100);
    return () => window.clearInterval(timer);
  }, [review, state]);
  const toggle = async () => {
    if (review && state === 'opening') {
      cancelled.current = true;
      opening.current?.getTracks().forEach((track) => track.stop());
      return;
    }
    if (state === 'busy' || state === 'opening' || (!client && !active.current)) return;
    setError('');
    let openingStream: MediaStream | null = null;
    try {
      const old = active.current;
      if (old) {
        setState('busy');
        await finishVoice(old);
        if (!mounted.current) return;
        if (id === null) {
          // Acknowledge only local persistence. The engine owns transcription from here.
          if (!(await onRecorded?.(old.dir))) {
            if (mounted.current) setState('save-error');
            return;
          }
          active.current = null;
          if (mounted.current) setState('idle');
          return;
        }
        active.current = null;
        saved.current = old.dir;
        setAudio(`${old.dir}/mic.webm`);
        if (!client) throw new Error(t('learning.voiceEngineWait'));
        const result = await client.dictateLearning(id, old.dir);
        if (!mounted.current) return;
        onText?.(result.text, result.audio);
        setState('idle');
        return;
      }
      cancelled.current = false;
      setDenied(false);
      setElapsed(0);
      setHeld(false);
      saved.current = null;
      setAudio(null);
      if (review) onStart();
      setState('opening');
      const permission = await window.desk.rec.ask('microphone');
      if (!mounted.current) return;
      if (cancelled.current) {
        setState('idle');
        return;
      }
      if (!permission) {
        setDenied(true);
        throw new Error(t('learning.micDenied'));
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
      openingStream = stream;
      opening.current = stream;
      if (!mounted.current || cancelled.current) {
        if (mounted.current) setState('idle');
        stream.getTracks().forEach((track) => track.stop());
        opening.current = null;
        return;
      }
      const mime = ['audio/webm;codecs=opus', 'audio/webm'].find((x) => MediaRecorder.isTypeSupported(x));
      const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      const result = await window.desk.rec.begin({
        slug: 'thought',
        title: t('learning.voiceThought'),
        script: [],
        tracks: ['mic'],
        mime: { mic: recorder.mimeType },
      });
      if (!mounted.current || cancelled.current) {
        if (mounted.current) setState('idle');
        stream.getTracks().forEach((track) => track.stop());
        opening.current = null;
        await window.desk.rec.end(result.sessionId, 0);
        return;
      }
      const lifecycle = recorderLifecycle(recorder);
      const failed = (error: unknown) => {
        void stopVoice(row);
        if (mounted.current && active.current === row) {
          setState('save-error');
          setError(errText(error));
        }
      };
      const row: VoiceCapture = {
        stream,
        session: result.sessionId,
        dir: result.dir,
        t0: performance.now(),
        writer: recordingQueue(failed),
        stop: lifecycle.stop,
        seq: 0,
      };
      recorder.ondataavailable = (event) => {
        if (!event.data.size) return;
        const seq = row.seq++;
        row.writer.add(async () =>
          window.desk.rec.chunk({
            sessionId: row.session,
            track: 'mic',
            seq,
            data: new Uint8Array(await event.data.arrayBuffer()),
          }),
        );
      };
      recorder.onerror = () => failed(new Error(t('learning.voiceInterrupted')));
      active.current = row;
      openingStream = null;
      opening.current = null;
      if (!review) onStart();
      lifecycle.start(500);
      setState('recording');
    } catch (e) {
      openingStream?.getTracks().forEach((track) => track.stop());
      opening.current = null;
      const row = active.current;
      if (row) await stopVoice(row);
      if (mounted.current) {
        setState(row ? 'save-error' : 'idle');
        if (e instanceof DOMException && e.name === 'NotAllowedError') {
          setDenied(true);
          setError(t('learning.micDenied'));
        } else setError(errText(e));
      }
    }
  };
  // Start on press so that a hold records the first syllable. Pointer capture
  // keeps the release paired with this button, even outside its bounds.
  const release = (pointer: number, interrupted = false) => {
    const down = press.current;
    if (!down || down.id !== pointer) return;
    press.current = null;
    if ((interrupted || performance.now() - down.since >= 350) && (state === 'opening' || state === 'recording'))
      void toggle();
  };
  useEffect(() => {
    const blur = () => {
      if (press.current) release(press.current.id, true);
    };
    window.addEventListener('blur', blur);
    return () => window.removeEventListener('blur', blur);
  });
  const live = state === 'recording';
  const unavailable =
    state === 'busy' || (!review && state === 'opening') || (state === 'idle' && (disabled || !client));
  return (
    <div className={review ? 'sr-voice' : undefined}>
      <button
        type="button"
        className="btn"
        data-testid="learning-dictate"
        data-state={state}
        aria-pressed={review ? live : undefined}
        title={review ? t('sr.autoHint') : undefined}
        disabled={unavailable}
        onPointerDown={(e) => {
          if (!review || unavailable || !e.isPrimary || e.button !== 0 || press.current) return;
          if (state === 'idle') {
            e.currentTarget.setPointerCapture(e.pointerId);
            press.current = { id: e.pointerId, since: performance.now() };
          }
          void toggle();
        }}
        onPointerUp={(e) => release(e.pointerId)}
        onPointerCancel={(e) => release(e.pointerId, true)}
        onLostPointerCapture={(e) => release(e.pointerId, true)}
        onContextMenu={(e) => {
          if (review) e.preventDefault();
        }}
        onClick={(e) => {
          if (!review || e.detail === 0) void toggle();
        }}
      >
        {review && live ? <Square className="ico" fill="currentColor" /> : <Mic className="ico" />}
        {state === 'save-error'
          ? t('rec.retrySave')
          : live
            ? review
              ? t(held ? 'sr.release' : 'sr.stop') + ' ' + fmtClock(elapsed)
              : t('learning.stopDictation')
            : state === 'busy'
              ? t(review ? 'sr.savingVoice' : 'learning.transcribing')
              : state === 'opening'
                ? t('learning.openingMic')
                : review
                  ? t('sr.mic')
                  : t('learning.dictate')}
      </button>
      {error && (
        <p role="alert">
          {error}
          {denied && (
            <button className="btn ghost sm" onClick={() => void window.desk.rec.openPrivacy('microphone')}>
              {t('sr.micSettings')}
            </button>
          )}
        </p>
      )}
      {audio && <audio controls src={media(audio)} style={{ maxWidth: '100%', marginTop: 8 }} />}
      {error && saved.current && state !== 'save-error' && (
        <button
          className="btn ghost sm"
          disabled={state !== 'idle' || !client}
          onClick={() =>
            void (async () => {
              if (!client || !saved.current || id === null) return;
              setState('busy');
              try {
                const r = await client.dictateLearning(id, saved.current);
                if (mounted.current) {
                  onText?.(r.text, r.audio);
                  setError('');
                }
              } catch (e) {
                if (mounted.current) setError(errText(e));
              } finally {
                if (mounted.current) setState('idle');
              }
            })()
          }
        >
          {t('fail.retry')}
        </button>
      )}
    </div>
  );
}
