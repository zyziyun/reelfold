// Home and the run page in a creator's words: the engine's own ids ("vlog-1", "main", "primary.final") read as the
// kind of video, the time left counts down from the engine's last word and goes once stale, the engine log starts
// folded, and the Studio's rows (Home's Running and Ready to post read them) carry the plain titles.
import { beforeAll, describe, expect, it } from 'vitest';
import { setLang } from '../../src/renderer/src/i18n';
import { freshEta, STALE_S } from '../../src/renderer/src/lib/liveStatus';
import { loadPane } from '../../src/renderer/src/lib/panes';
import { isEngineName, plainClip, plainJob, plainProject } from '../../src/renderer/src/lib/plainTitle';
import { studioRows } from '../../src/renderer/src/lib/studio';
import type { HistoryItem } from '../../src/shared/v02';
import type { Clip } from '../../src/shared/v04';

const NOW = 1_800_000_000;
const item = (id: string, x: Partial<HistoryItem> = {}): HistoryItem =>
  ({ kind: 'project', id, dir: `/p/${id}`, name: 'vlog-1', type: 'vlog', recipe: 'vlog', client: null, created: NOW - 100, updated: NOW - 50, counts: { total: 1, green: 1, red: 0, approved: 0, done: 1, failed: 0 }, status: 'done', thumb: null, sources: ['engine'], opened: false, openable: true, ...x }) as HistoryItem;
const clip = (id: string, x: Partial<Clip> = {}): Clip => ({ id, title: id, state: 'done', files: [{ path: `/v/${id}.mp4`, aspect: '9:16' }], cover: null, post: null, duration: 19, ...x }) as Clip;

beforeAll(() => setLang('en'));

describe('plain titles', () => {
  it('knows the engine’s own ids from names she (or the AI) gave', () => {
    for (const x of ['vlog-1', 'talkinghead-1', 'main', 'primary.final', 'clip_3', '', null]) expect(isEngineName(x)).toBe(true);
    for (const x of ['A few quiet moments', 'recording', 'Trip to Kyoto', 'demo.mp4', '评测', 'trip-2026']) expect(isEngineName(x)).toBe(false);
  });
  it('a project reads as its kind of video, a piece as its project (numbered when there are several)', () => {
    expect(plainProject({ name: 'vlog-1', type: 'vlog' })).toBe('Vlog');
    expect(plainProject({ name: 'talkinghead-1', type: 'talkinghead' })).toBe('Talking head');
    expect(plainProject({ name: 'x-2', type: null })).toBe('Video');
    expect(plainProject({ name: 'A few quiet moments', type: 'vlog' })).toBe('A few quiet moments');
    expect(plainClip('main', { name: 'vlog-1', type: 'vlog' })).toBe('Vlog');
    expect(plainClip('primary.final', { name: 'Kyoto', type: 'vlog' }, [2, 3])).toBe('Kyoto 2');
    expect(plainClip('Sunset', { name: 'vlog-1', type: 'vlog' }, [1, 2])).toBe('Sunset');
    expect(plainJob('main', { name: 'talkinghead-1', type: 'talkinghead' })).toBe('Talking head');
  });
  it('the Studio rows (Home’s Running and Ready to post) carry them', () => {
    const rows = studioRows([item('aaaaaaaaaaaa')], [], { aaaaaaaaaaaa: [clip('main')] }, [], [], NOW);
    expect(rows.map((r) => [r.title, r.project, r.group])).toEqual([['Vlog', 'Vlog', 'ready']]);
    const two = studioRows([item('bbbbbbbbbbbb', { name: 'Kyoto' })], [], { bbbbbbbbbbbb: [clip('primary.final'), clip('cut-2')] }, [], [], NOW);
    expect(two.map((r) => r.title).sort()).toEqual(['Kyoto 1', 'Kyoto 2']);
  });
  it('a clip titled with its job id ("talk", "001") reads as its project (UX judge r2: rows said "001" / "talk")', () => {
    expect(isEngineName('001')).toBe(true);
    expect(plainClip('talk', { name: 'Short talk', type: 'talkinghead' }, null, 'talk')).toBe('Short talk');
    expect(plainClip('001', { name: 'Failed script', type: 'explainer' })).toBe('Failed script');
    expect(plainClip('talk', { name: 'Q&A cut', type: 'talkinghead' }, [1, 2], 'talk')).toBe('Q&A cut 1');
    expect(plainClip('Why I quit', { name: 'Short talk' }, null, 'talk')).toBe('Why I quit');
    const one = studioRows([item('cccccccccccc', { name: 'Short talk' })], [], { cccccccccccc: [clip('talk')] }, [], [], NOW);
    expect(one.map((r) => [r.title, r.project])).toEqual([['Short talk', 'Short talk']]);
  });
});

describe('time left', () => {
  it('counts down from the heartbeat that said it', () => {
    expect(freshEta(90, NOW - 30, NOW)).toBe(60);
    expect(freshEta(90, null, NOW)).toBe(90);
  });
  it('goes once used up or stale (never a "1 min left" that does not move)', () => {
    expect(freshEta(60, NOW - 61, NOW)).toBeNull();
    expect(freshEta(600, NOW - STALE_S - 1, NOW)).toBeNull();
    expect(freshEta(null, NOW, NOW)).toBeNull();
    expect(freshEta(0, NOW, NOW)).toBeNull();
  });
});

describe('the run page’s engine log', () => {
  const store = (v: Record<string, unknown> = {}) => ({ getItem: () => JSON.stringify(v) });
  it('starts folded until she opens it; her own choice is kept', () => {
    expect(loadPane('run.live', store()).collapsed).toBe(true);
    expect(loadPane('run.side', store()).collapsed).toBe(true);
    expect(loadPane('run.live', store({ 'run.live': { size: 300, collapsed: false } })).collapsed).toBe(false);
    expect(loadPane('studio.list', store()).collapsed).toBe(false);
  });
});
