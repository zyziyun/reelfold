// Phone companion: the engine's event stream (GET /api/stream, server-sent events) as event types, reconnecting
// while someone listens. Only the type is passed on: the phone re-reads what changed through the allow-list.
export type StreamOpen = (signal: AbortSignal) => Promise<Response | null>;

/** "event: x\ndata: ..." blocks -> types (pure, unit-tested); returns the unfinished tail */
export function sseTypes(buf: string, on: (type: string) => void): string {
  let i: number;
  while ((i = buf.indexOf('\n\n')) >= 0) {
    const block = buf.slice(0, i);
    buf = buf.slice(i + 2);
    const m = /^event: ?(.+)$/m.exec(block);
    if (m) on(m[1].trim());
  }
  return buf;
}

export function engineEvents(openStream: StreamOpen, on: (type: string) => void, retryMs = 2000): () => void {
  const ac = new AbortController();
  let stopped = false;
  void (async () => {
    const dec = new TextDecoder();
    while (!stopped) {
      try {
        const r = await openStream(ac.signal);
        if (r?.ok && r.body) {
          const reader = r.body.getReader();
          let buf = '';
          for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            buf = sseTypes(buf + dec.decode(value, { stream: true }), on);
          }
        }
      } catch {
        /* engine restarting, or stopped */
      }
      if (!stopped) await new Promise((r) => setTimeout(r, retryMs));
    }
  })();
  return () => {
    stopped = true;
    ac.abort();
  };
}
