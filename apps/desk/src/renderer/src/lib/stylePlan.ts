import { VIDEO_STYLE_COLORS } from '../theme/videoStyle';
import type { EditOp, OutputDoc } from '../../../shared/v04';

export const styles = [
  ['knowledge', VIDEO_STYLE_COLORS[0], 'rise', 1.05, 16],
  ['rapid', VIDEO_STYLE_COLORS[1], 'pop', 1.17, 7],
  ['cinema', VIDEO_STYLE_COLORS[2], 'fade', 1.06, 22],
  ['launch', VIDEO_STYLE_COLORS[3], 'slide', 1.12, 10],
  ['magazine', VIDEO_STYLE_COLORS[4], 'rise', 1.08, 13],
  ['documentary', VIDEO_STYLE_COLORS[5], 'fade', 1.04, 24],
] as const;
export type Recipe = (typeof styles)[number];
export type Suggestion = Extract<EditOp, { op: 'effect_add' }> & {
  end: number;
  params: Record<string, unknown>;
};
type Cue = { text: string; start: number; end: number };
type Input = Pick<OutputDoc, 'words' | 'captions' | 'cuts' | 'trim' | 'duration' | 'effects' | 'title'>;

function speech(doc: Input) {
  const captions = doc.captions.filter((c) => !c.removed && c.text.trim());
  if (doc.captions.length) return captions;
  const cues: Cue[] = [];
  for (const w of doc.words) {
    const last = cues.at(-1);
    if (!last || w.t - last.end > 0.55 || last.text.length >= 30 || /[。！？.!?]$/.test(last.text))
      cues.push({ text: w.w, start: w.t, end: w.te });
    else {
      last.text += (/\w$/.test(last.text) && /^\w/.test(w.w) ? ' ' : '') + w.w;
      last.end = w.te;
    }
  }
  return cues;
}

// Preserve the connective (including negations). Never invent a causal link between unrelated cues.
export function diagram(text: string) {
  const contrast = text.split(/(?=而是|但是|却是|\bbut\b|\bwhereas\b)/iu);
  const chain = text.split(/(?=然后|接着|最后|\bthen\b|\bfinally\b)/iu);
  const valid = (items: string[]) => items.length >= 2 && items.length <= 3 && items.every((s) => s.trim().length >= 2 && s.length <= 54);
  if (contrast.length === 2 && valid(contrast)) return { kind: 'contrast', items: contrast };
  if (/(首先|第一步|先把|先用|\bfirst\b)/iu.test(chain[0]) && valid(chain)) return { kind: 'chain', items: chain };
  return null;
}

export function usableCues(doc: Input) {
  return speech(doc)
    .filter(
      (c) =>
        c.start >= (doc.trim?.start ?? 0) &&
        c.end <= (doc.trim?.end ?? doc.duration) &&
        c.end > c.start &&
        !doc.cuts.some((x) => x.start < c.end && x.end > c.start),
    )
    .map(({ start, end, text }) => ({ start, end, text }));
}
export type Visual = Omit<Suggestion, 'op'>;
export function planStyle(doc: Input, recipe: Recipe, dense: boolean, heading: string, visuals: Visual[] = [], referenceShot?: number) {
  const [name, color, anim, scale, interval] = recipe;
  const start = Math.max(0.1, doc.trim?.start ?? 0);
  const end = Math.min(doc.duration, doc.trim?.end ?? doc.duration);
  const plan: Suggestion[] = [];
  const occupied = [...doc.cuts, ...doc.effects];
  function add(effect: string, a: number, dur: number, params: Suggestion['params']) {
    const b = Math.min(end, a + dur);
    if (
      a < start ||
      b - a < Math.min(dur * 0.75, 2) ||
      occupied.some((x) => x.start < b && x.end > a) ||
      plan.some((x) => x.start < b + 0.5 && x.end > a - 0.5)
    )
      return false;
    plan.push({ op: 'effect_add', effect, start: a, end: b, params });
    return true;
  }
  const cues = usableCues(doc);
  for (const x of visuals) {
    if (!['media-insert', 'explanation-card'].includes(x.effect) || !(x.end > x.start && x.end <= end)) continue;
    add(x.effect, x.start, x.end - x.start, x.params);
  }
  const title = heading.trim();
  // Use the measured shot spacing for accents, then snap to speech and
  // obey the same collision and density limits as a manual style.
  const pace = referenceShot && Number.isFinite(referenceShot) && referenceShot > 0
    ? Math.max(3, referenceShot * (dense ? 1 : 2))
    : dense ? interval * 0.65 : interval;
  const gap = Math.max(pace, (end - start) / 16);
  let next = start;
  for (let i = 0; i < cues.length && plan.length < 12; i++) {
    const c = cues[i];
    const a = Math.max(start, c.start);
    if (a < next || /^(但是|而是|but\b)/iu.test(c.text.trim())) continue;
    let text = c.text.trim();
    let info = diagram(text);
    for (let j = i + 1; !info && j <= i + 2 && j < cues.length; j++) {
      if (doc.cuts.some((x) => x.start < cues[j].end && x.end > c.start) || cues[j].start - cues[j - 1].end > 0.6 || cues[j].start - a > 5)
        break;
      text += ' ' + cues[j].text.trim();
      info = diagram(text);
    }
    if (
      info &&
      title &&
      title.length <= 44 &&
      !info.items.some((s) => /[让或把也在]$/.test(s.trim())) &&
      add('explanation-card', a, Math.min(7, Math.max(3.5, text.length / 7)), {
        title,
        ...info,
      })
    )
      next = a + gap;
  }
  if (title && title.length <= 44) {
    if (name === 'documentary') add('chapter-rule', start, 3, { label: title, index: 1, anim });
    else if (name === 'launch') add('lower-third', start, 2.7, { name: title, anim, y: 0.67 });
    else if (name === 'magazine') add('quote-card', start, 3, { text: title, anim, y: 0.28 });
    else if (name === 'knowledge' && title.length <= 22)
      add('marker-sweep', start, 2.4, {
        text: title,
        surface: 'paper',
        anim,
        y: 0.22,
      });
    else if (name === 'cinema' || title.length > 22) add('chapter-card', start, 2.2, { title, index: 1, accent: color });
    else if (title.length <= 22)
      add('pop-words', start, 1.9, {
        text: title,
        anim,
        color,
        size: 0.055,
        y: 0.26,
      });
  }
  next = start + gap * 0.45;
  for (const c of cues) {
    if (plan.length >= 16) break;
    const text = c.text.trim();
    const a = Math.max(start, c.start);
    if (a < next || text.length < 6 || text.length > 42 || c.end - a < 1.3 || /^(然后|所以|就是|嗯|呃)|[的了就和把让在也会]$/.test(text))
      continue;
    const quote = name === 'magazine' || name === 'documentary' || text.length > 18;
    if (name === 'cinema') break;
    if (text === title || plan.some((x) => x.params.text === text)) continue;
    if (plan.some((x) => Math.abs(x.start - a) < gap * 0.65)) continue;
    if (text.length <= 18 && (name === 'knowledge' || name === 'launch' || name === 'magazine')) {
      const fx = name === 'knowledge' ? 'marker-sweep' : name === 'launch' ? 'callout-bubble' : 'stacking-stamps';
      if (add(fx, a, Math.min(c.end - a, 3), { text, anim, x: 0.5, y: 0.23 })) next = a + gap;
      continue;
    }
    if (
      add(
        quote ? 'quote-card' : 'pop-words',
        a,
        Math.min(c.end - a, quote ? 4 : 2),
        quote ? { text, anim, y: 0.68, width: 0.72 } : { text, color, anim, y: 0.24, size: 0.055 },
      )
    )
      next = a + gap;
  }
  for (let a = start + (plan.length ? 3 : 0); a < end && plan.length < 20; a += gap) {
    // Align camera motion to the next phrase. Keep silent footage on a measured cadence.
    const beat = cues.find((c) => c.start >= a && c.start < a + gap * 0.7);
    const at = beat?.start ?? a;
    const d = Math.min(name === 'rapid' ? 1.3 : 3.6, end - at);
    if (d >= 1 && !plan.some((x) => Math.abs(x.start - a) < Math.min(2.8, gap * 0.45)))
      add('punch-in', at, d, {
        scale,
        in_dur: d * (name === 'rapid' ? 0.14 : 0.4),
        out_dur: d * 0.4,
      });
  }
  return plan.sort((a, b) => a.start - b.start);
}
