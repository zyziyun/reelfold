// A local hint for opening the file picker. The model never chooses a path.
export const asksForInsert = (text: string) => /插入|穿插|[插加]一小?段|\binsert\b|insérer|加一个.*片段/i.test(text);

export type EditOp =
  | 'ai'
  | 'cut'
  | 'speed'
  | 'separate'
  | 'extend'
  | 'triptych'
  | 'warm'
  | 'cool'
  | 'mono'
  | 'brightness'
  | 'highlights'
  | 'level'
  | 'tilt'
  | 'insert'
  | 'photo'
  | 'smooth'
  | 'denoise'
  | 'crop'
  | 'blend'
  | 'deflicker'
  | 'freeze'
  | 'reject';
export interface SourceEdit {
  op: EditOp;
  start?: number;
  end?: number;
  value?: number;
  clip?: { path: string; duration?: number; ref?: ReviewRef };
  photos?: { path: string }[];
  motion?: 'straight' | 'settle' | 'spin' | 'spinBack' | 'levelPulse' | 'nw' | 'ne' | 'sw' | 'se' | 'push' | 'pulse' | 'parallax' | 'rotate' | 'tilt' | 'still';
  side?: 'left' | 'right' | 'top' | 'bottom' | 'center';
  animate?: boolean;
  trimIn?: number;
  trimOut?: number;
}
export interface ReviewHint {
  fromModel?: boolean;
  scope?: 'point' | 'clip';
  id: string;
  at: number;
  reason: 'room' | 'fastAction' | 'edgeSpot' | 'exposure' | 'dim' | 'repetition' | 'unusable' | 'cast' | 'detail' | 'inset' | 'lights' | 'horizon' | 'focus' | 'pattern' | 'edge' | 'edgeAll' | 'rumble' | 'soft' | 'flicker' | 'blank' | 'blocked';
  edit: SourceEdit;
}
export interface SourceNote extends SourceEdit {
  scope?: ReviewHint['scope'];
  audio?: string;
  voice?: 'queued' | 'running' | 'failed' | 'silence';
  origin?: ReviewHint['reason'];
  hint?: string;
  id: string;
  at: number;
  text: string;
  choice?: 'original' | 'accept' | 'both';
  proposal?: SourceEdit;
  request?: SourceEdit;
  fromModel?: boolean;
  review?: boolean;
}
export interface ReviewLine {
  start: number;
  end: number;
  text: string;
  repeat?: boolean;
  fact?: boolean;
}
export interface ReviewVersion {
  story?: { at: number; text: string }[];
  discarded?: boolean;
  corrections?: Record<number, { original: string; text: string; key: string }>;
  annotations?: Record<number, { original: string; text: string }>;
  stamp?: string;
  hasAudio?: boolean;
  track?: { path: string; stamp: string };
  kind?: 'photo';
  poster?: string;
  width?: number;
  height?: number;
  motion?: 'push' | 'pulse' | 'still';
  settings?: { turns: number; duration: number; motion?: string };
  scan?: {
    state: 'checking' | 'ready' | 'failed';
    analysis?: {
      lines?: number;
      frames: number;
      faceChecks: number;
      audioSeconds: number;
      db?: number;
      peaks?: number;
      rumble?: number;
      backgroundDb?: number;
      pulses?: { possibleMusic?: boolean; start: number; end: number; bpm: number }[];
      asr: 'missing' | 'none' | 'silent' | 'failed' | 'ready';
      transcript?: string;
    };
    vision?: boolean;
    provider?: string;
    model?: string;
    progress?: { model: string; sampled: number; total: number };
    localUnavailable?: boolean;
    hints: ReviewHint[];
  };
  path: string;
  duration: number;
  fps?: number;
  parent?: number;
  round?: number;
  notes?: SourceNote[];
  edits?: SourceEdit[];
  mapping?: { offset: number; start: number; rate: number; inserted: boolean }[];
}
export interface ReviewRow {
  id: string;
  turns?: number;
  editingRound?: number;
  selected?: number;
  state: 'open' | 'queued' | 'running' | 'failed' | 'done' | 'rejected';
  cutKey?: string;
  error?: 'overcut' | 'speech' | 'plan' | 'render' | 'interrupted' | 'clarify' | 'conflict' | 'noAudio';
  detail?: string;
  versions: ReviewVersion[];
  notes: SourceNote[];
}
export type StoryDraft = { model: string; vision: boolean; narration: string; check: string; reason: string; choice: string };
export interface ReviewBatch {
  brief?: { topic: string; context: string; references: string };
  origin?: { item: string; clip: string };
  title?: string;
  id: string;
  round: number;
  skipped?: string[];
  rows: ReviewRow[];
}
export interface ReviewData {
  archived?: string;
  nextBatch?: string;
  revision: number;
  batches: ReviewBatch[];
}

export function frameChoices(text: string) {
  if (!/(?:这|当前)(?:一|1)?[帧针]|(?:this|current) frame|cette image/i.test(text) ||
      /不要|不需要|不用|别|禁止|删|剪掉|音频|声音|字幕|文字|not |ne pas|audio/i.test(text)) return [];
  if (/手|遮挡|hand|crop|裁边|裁掉|main\b/i.test(text)) return ['left', 'right', 'bottom'] as const;
  if (/不对|有问题|不好|不太合适|不合适|wrong|bad|problème/i.test(text)) return ['brighter', 'darker', 'smooth'] as const;
  return [];
}
export const asksForCorrection = (text: string) =>
  /(?:字幕|转写|文字|错字|transcript|subtitle|caption|sous.titre)/i.test(text);
export const asksForPhoto = (text: string) => /(?<!像)照片|相片|图片|相册|叠图|剪贴画|拼贴画|collage|photo|image|picture/i.test(text);
export const asksForVideo = (text: string) => /视频|片段|vlog|video|vidéo|clip/i.test(text);
export const asksToExclude = (text: string) =>
  /^(?:我)?(?:整个?|这(?:一)?(?:个|条|段|部)?|这整条)(?:视频|片子?|素材)?(?:都|就)?(?:不要了?|删掉|弃用|扔掉)[。！!\s]*$|^(?:删除|删掉|去掉|不要|弃用)(?:这)?(?:一|整)(?:条|段|个|部)(?:视频|素材|片子?)?[。！!\s]*$|^(?:discard|reject|exclude|drop) (?:this|the whole|this entire) (?:clip|video)[.!\s]*$/i.test(
    text.trim(),
  );
export function photoOptions(words: string) {
  // Do not turn the position ("在第50秒") into the hold duration.
  const text = words.replace(
    /(?:在\s*第?|第|\bat\s+)\s*(?:\d+(?:\.\d+)?|[一二两三四五六七八九十百]+)\s*(?:秒钟?|seconds?\b|s\b)/gi,
    '',
  );
  const match = [...text.matchAll(/(\d+(?:\.\d+)?|[一二两三四五六七八九十])\s*(秒|seconds?\b|s\b)/gi)].at(-1);
  const seconds = !match
    ? 3
    : /^\d/.test(match[1])
      ? Number(match[1])
      : '零一二三四五六七八九十'.indexOf(match[1].replace('两', '二'));
  const side: SourceEdit['side'] = /左|left/i.test(words) ? 'left' : /右|right/i.test(words) ? 'right' : 'center';
  return { side, seconds, animate: !/静态|不要动画|不动|static/i.test(words) };
}
export const selectedIndex = (row: ReviewRow) => row.selected ?? row.versions.length - 1;
export const selectedVersion = (row: ReviewRow) => row.versions[selectedIndex(row)];

export function reviewName(row: ReviewRow) {
  const name = row.versions[0].path.split(/[\\/]/).pop() || 'Clip';
  const base = name.replace(/\.[^.]+$/, '').slice(0, 100);
  return selectedIndex(row) === 0 ? base : base + ' - v' + selectedIndex(row);
}

// Versions may branch. Only an ancestor on this path can supply a corresponding frame.
export function reviewTimeAt(row: ReviewRow, at: number, target: number): number | null {
  let index = selectedIndex(row);
  while (index !== target) {
    const version = row.versions[index];
    if (!version || index <= 0) return null;
    const parent = version.parent ?? index - 1;
    const part = version.mapping?.findLast((m) => m.offset <= at);
    if (!part || part.inserted || parent < 0 || parent >= index) return null;
    at = part.start + (at - part.offset) * part.rate;
    index = parent;
  }
  return Number.isFinite(at) && at >= 0 ? at : null;
}

export function reviewNoteTime(n: SourceNote) {
  return n.origin ? n.at : (n.proposal?.start ?? n.request?.start ?? n.start ?? n.at);
}

const sourceFile = (row: ReviewRow) => row.versions[0].path.split(/[\\/]/).pop() || 'Clip';

export function reviewClipLabel(row: ReviewRow, number?: number, title?: string) {
  const file = title || sourceFile(row);
  return number === undefined ? file : '#' + number + ' · ' + file;
}

// Use the full queue position, including rejected clips. Rows are append-only within a batch.
export function reviewClipNumbers(rows: ReviewRow[], title?: string) {
  const key = (name: string) => name.normalize().toLowerCase();
  // The queue may show a custom first title, but handoffs always use the source filename.
  const names = rows.map((row, i) => {
    const file = sourceFile(row);
    return i === 0 && title && key(title) !== key(file) ? [file, title] : [file];
  });
  const owners = new Map<string, number>();
  const numbered = new Set<number>();
  names.forEach((labels, i) => {
    for (const label of labels) {
      const k = key(label);
      const previous = owners.get(k);
      if (previous !== undefined) numbered.add(previous).add(i);
      owners.set(k, i);
    }
  });
  // A real filename may itself be "#1 · 001.mp4". Follow such collisions
  // until exhausted. Set iteration visits each newly numbered row just once.
  for (const i of numbered) {
    for (const label of names[i]) {
      const other = owners.get(key(reviewClipLabel(rows[i], i + 1, label)));
      if (other !== undefined) numbered.add(other);
    }
  }
  return rows.map((_, i) => numbered.has(i) ? i + 1 : undefined);
}

export function reviewCueSheet(
  row: ReviewRow,
  labels: { clipNumber?: number; version: string; original: string; whole: string; unmapped: string },
  clock: (seconds: number) => string,
  describe: (note: SourceNote) => string,
) {
  const file = reviewClipLabel(row, labels.clipNumber);
  const lines = row.notes.map((note) => {
    let point = labels.whole;
    if (note.scope !== 'clip') {
      const time = reviewNoteTime(note);
      point = clock(time);
      if (selectedIndex(row) > 0) {
        const original = reviewTimeAt(row, time, 0);
        point += ' · ' + (original === null ? labels.unmapped : labels.original + ' ' + clock(original));
      }
    }
    return point + ' — ' + describe(note).trim().replace(/\s+/g, ' ');
  });
  return [file + ' · ' + labels.version, ...lines].join('\n');
}

// A quote stays on its own source clock, even when two versions share a filename.
export interface ReviewRef {
  batch: string;
  row: string;
  index: number;
  stamp: string;
  transcript?: string;
}
export interface ReviewSpan extends ReviewRef {
  start: number;
  end: number;
  text: string;
}

export function resolveSpan(batches: ReviewBatch[], span: ReviewSpan) {
  const row = batches.find((b) => b.id === span.batch)?.rows.find((r) => r.id === span.row);
  if (!row || row.state === 'rejected' || selectedIndex(row) !== span.index) return;
  const item = selectedVersion(row);
  if (!item.stamp || item.stamp !== span.stamp || item.discarded || item.kind === 'photo' ||
      (span.transcript && span.transcript !== item.scan?.analysis?.transcript)) return;
  return item;
}

export function validSpan(item: ReviewVersion, { start, end }: ReviewSpan) {
  return Number.isFinite(start) && Number.isFinite(end) && start >= 0 && end <= item.duration && end - start >= .1 - 1e-8;
}

export type ReviewHit = ReviewSpan & { kind: 'quote' | 'fixed' | 'memo'; line?: number };

export function findReviewLines(batch: string, row: ReviewRow, lines: ReviewLine[], query: string) {
  const item = selectedVersion(row);
  const hits: ReviewHit[] = [];
  if (!item.stamp || item.kind === 'photo' || item.discarded || row.state === 'rejected') return hits;
  const ref = { batch, row: row.id, index: selectedIndex(row), stamp: item.stamp };
  const key = item.scan?.analysis?.transcript;
  const normalize = (s: string) => s.normalize('NFKC').toLowerCase().replace(/\s+/g, '');
  const needle = normalize(query);
  function add(text: string, start: number, end: number, kind: ReviewHit['kind'], line?: number) {
    if (!text || !needle || !normalize(text).includes(needle)) return;
    start = Math.max(0, Math.min(start, item.duration - .1));
    end = Math.min(item.duration, Math.max(start + .1, end));
    hits.push({ ...ref, text, start, end, kind, line, transcript: line == null ? undefined : key });
  }
  lines.forEach(({ start, end, text }, i) => {
    const fix = item.corrections?.[i], note = item.annotations?.[i];
    if (fix && fix.key === key && fix.original === text) add(fix.text, start, end, 'fixed', i);
    else add(text, start, end, 'quote', i);
    if (note?.original === text) add(note.text, start, end, 'memo', i);
  });
  for (const { at, text } of item.story ?? []) add(text, at - 1.5, at + 1.5, 'memo');
  for (const n of row.notes) {
    const at = reviewNoteTime(n);
    if (n.start != null && n.end != null && n.scope !== 'clip') add(n.text, n.start, n.end, 'memo');
    else add(n.text, at - 1.5, at + 1.5, 'memo');
  }
  return hits.sort((a, b) => a.start - b.start);
}
