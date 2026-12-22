// Local, bounded shot-change estimate. A global colour change and a local
// displacement must agree, so a rapid pan alone does not count as a cut.
export function change(a: Uint8ClampedArray, b: Uint8ClampedArray) {
  const bins = new Int32Array(64);
  const bin = (x: Uint8ClampedArray, i: number) => (x[i] >> 6) * 16 + (x[i+1] >> 6) * 4 + (x[i+2] >> 6);
  let delta = 0;
  for (let i = 0; i < a.length; i += 4) {
    bins[bin(a,i)]++;
    bins[bin(b,i)]--;
    for (let j = 0; j < 3; ++j) delta += Math.abs(a[i+j] - b[i+j]);
  }
  const pixels = a.length / 4;
  const colour = bins.reduce((s,v) => s + Math.abs(v), 0) / (2 * pixels);
  const motion = delta / (pixels * 3);
  // A similar palette can hide a hard cut. A dissolve changes colour more than position.
  return (motion >= 32 && colour >= 0.20) || (motion >= 20 && colour >= 0.32);
}

export function rhythm(duration: number, edges: number[]) {
  const cuts: number[] = [];
  for (const time of edges) {
    if (time - (cuts.at(-1) ?? 0) >= 0.45 && duration - time >= 0.25) cuts.push(time);
  }
  const lengths = [...cuts, duration].map((x,i) => x - (cuts[i-1] ?? 0)).sort((a,b) => a-b);
  const i = (lengths.length-1) / 2;
  const median = (lengths[Math.floor(i)] + lengths[Math.ceil(i)]) / 2;
  return { duration, median, cuts };
}

function seek(v: HTMLVideoElement, time: number, signal: AbortSignal) {
  return new Promise<void>((resolve,reject) => {
    if (signal.aborted) return reject(Error('cancelled'));
    const end = (ok: boolean) => {
      clearTimeout(timer);
      signal.removeEventListener('abort', fail);
      v.removeEventListener('seeked', done);
      v.removeEventListener('error', fail);
      if (ok) resolve(); else reject(Error('seek'));
    };
    const fail = () => end(false);
    const done = () => end(true);
    const timer = setTimeout(fail, 8000);
    signal.addEventListener('abort', fail);
    v.addEventListener('seeked', done);
    v.addEventListener('error', fail);
    v.currentTime = time;
  });
}
export async function sampleRhythm(v: HTMLVideoElement, signal: AbortSignal, progress: (p:number) => void) {
  const d = Math.min(60, v.duration);
  const c = document.createElement('canvas');
  c.width = 80;
  c.height = 45;
  const ctx = c.getContext('2d', {willReadFrequently:true});
  if (!ctx || !(d > 0)) throw Error('video');
  let previous: Uint8ClampedArray | null = null;
  const edges: number[] = [];
  for (let i=0; i/4 < d; ++i) {
    await seek(v, i/4, signal);
    ctx.drawImage(v,0,0,c.width,c.height);
    const pixels = ctx.getImageData(0,0,c.width,c.height).data;
    if (previous && change(previous,pixels)) edges.push(i/4);
    previous = pixels;
    progress(Math.floor(100*i/4/d));
  }
  return rhythm(d, edges);
}
