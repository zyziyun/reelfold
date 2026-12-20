// Phone companion: the only engine calls a paired phone may make (pure, unit-tested). The desktop checks every
// decrypted request against this list before it reaches the engine; anything else is refused with 403.

const ITEM = '[0-9a-f]{12}';

const RULES: { m: 'GET' | 'POST'; re: RegExp; body?: (b: unknown) => boolean }[] = [
  { m: 'GET', re: /^\/api\/history(\?(q=[^&]{0,80}&?)?)?$/ },
  { m: 'GET', re: new RegExp(`^/api/history/item/${ITEM}$`) },
  { m: 'GET', re: new RegExp(`^/api/history/item/${ITEM}/progress(\\?n=\\d{1,3})?$`) },
  { m: 'POST', re: new RegExp(`^/api/history/item/${ITEM}/(stop|resume)$`), body: (b) => b === undefined || b === null || (isObj(b) && Object.keys(b).length === 0) },
  { m: 'POST', re: new RegExp(`^/api/review/${ITEM}$`), body: reviewBody },
  { m: 'GET', re: /^\/api\/inbox$/ },
  { m: 'POST', re: /^\/api\/inbox\/answer$/, body: answerBody },
  { m: 'POST', re: /^\/api\/inbox\/undo$/, body: (b) => isObj(b) && keys(b.keys) && Object.keys(b).length === 1 },
  { m: 'GET', re: new RegExp(`^/api/outputs/${ITEM}$`) },
];

function isObj(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === 'object' && !Array.isArray(v);
}

function reviewBody(b: unknown): boolean {
  if (!isObj(b) || typeof b.variant !== 'string' || !b.variant || b.variant.length > 8192) return false;
  if (Object.keys(b).length === 1) return true;
  if (typeof b.at !== 'number' || !Number.isFinite(b.at) || b.at < 0 || b.at > 86400) return false;
  return Object.keys(b).length === 2 || (Object.keys(b).length === 4 && typeof b.note === 'string' &&
    !!b.note.trim() && b.note.length <= 500 && typeof b.id === 'string' && /^[a-zA-Z0-9_-]{8,64}$/.test(b.id));
}

function keys(v: unknown): boolean {
  return Array.isArray(v) && v.length === 1 && typeof v[0] === 'string' && /^[0-9a-f]{16}$/.test(v[0]);
}

/** One item at a time: the step's default (no answer) or a "don't" for a publish / edit-list question. */
function answerBody(b: unknown): boolean {
  if (!isObj(b) || !keys(b.keys)) return false;
  const rest = Object.keys(b).filter((k) => k !== 'keys');
  if (rest.length === 0) return true;
  if (rest.length !== 1 || rest[0] !== 'answer') return false;
  const a = b.answer;
  return isObj(a) && Array.isArray(a.approve) && a.approve.length === 0 && Array.isArray(a.keep) && a.keep.every((x) => typeof x === 'string' && x.length < 40) && a.keep.length <= 500 && Object.keys(a).every((k) => k === 'approve' || k === 'keep');
}

export function allowed(method: string, path: string, body?: unknown): boolean {
  if (path.length > 300 || path.includes('..') || path.includes('#')) return false;
  const r = RULES.find((x) => x.m === method && x.re.test(path));
  if (!r) return false;
  if (method === 'GET') return body === undefined || body === null;
  return r.body ? r.body(body) : false;
}

/** Engine stream events worth a phone refresh (the phone re-reads; the event itself carries nothing of hers). */
export const PHONE_EVENTS = new Set(['status', 'run-start', 'run-exit', 'batches', 'inbox', 'intake', 'output-render', 'output-edit']);
