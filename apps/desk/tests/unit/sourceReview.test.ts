import { describe, expect, it } from 'vitest';
import {
  asksForInsert,
  asksForVideo,
  asksToExclude,
  asksForPhoto,
  photoOptions,
  reviewName,
  reviewClipLabel,
  reviewClipNumbers,
  reviewTimeAt, reviewNoteTime, reviewCueSheet,
  selectedVersion, findReviewLines, resolveSpan, validSpan,
  type ReviewRow,
} from '../../src/shared/sourceReview';

describe('reviewing footage', () => {
  it('recognizes requests to exclude the whole clip without matching a trim', () => {
    expect(asksToExclude('这条视频不要了')).toBe(true);
    expect(asksToExclude('这个片都不要了')).toBe(true);
    expect(asksToExclude('删掉这一段视频')).toBe(true);
    expect(asksToExclude('不要删掉这个片')).toBe(false);
    expect(asksToExclude('把开头这段删掉')).toBe(false);
    for (const text of ['这里插一小段 vlog', '穿插一小段视频', '加一段视频', 'Insert a new clip here']) {
      expect(asksForVideo(text)).toBe(true);
      expect(asksForInsert(text)).toBe(true);
    }
    expect(asksForInsert('这段视频慢一点')).toBe(false);
  });
  it('distinguishes the hold duration from the playhead position', () => {
    expect(asksForPhoto('在这一帧盖几张照片')).toBe(true);
    expect(photoOptions('在第50秒把照片盖在左边')).toEqual({ side: 'left', seconds: 3, animate: true });
    expect(photoOptions('在第50秒右边叠图，静态停留两秒')).toEqual({ side: 'right', seconds: 2, animate: false });
    expect(photoOptions('add a photo at 15s for 1.5 seconds')).toEqual({ side: 'center', seconds: 1.5, animate: true });
  });
  it('names separate outputs after their original files and respects restored selections', () => {
    const row = (id: string): ReviewRow => ({
      id,
      state: 'done',
      notes: [],
      versions: [id, id + '-1', id + '-2'].map((path) => ({ path, duration: 1 })),
    });
    const rows = [{ ...row('a'), selected: 0 }, row('b')];
    expect(selectedVersion(rows[0]).path).toBe('a');
    expect(rows.map(reviewName)).toEqual(['a', 'b - v2']);
    const clip = row('C:\\Trip\\Day 1.MOV');
    expect(reviewName(clip)).toBe('Day 1 - v2');
    expect(reviewName({ ...clip, selected: 1 })).toBe('Day 1 - v1');
  });
});

describe('review handoff', () => {
  const row: ReviewRow = {
    id: 'one', state: 'open',
    versions: [
      { path: 'C:\\private\\demo.mp4', duration: 100 },
      { path: 'cut.mp4', duration: 88, mapping: [{ offset: 0, start: 12, rate: 1, inserted: false }] },
      { path: 'other.mp4', duration: 50 },
      { path: 'fast.mp4', duration: 44, parent: 1, mapping: [
        { offset: 0, start: 0, rate: 2, inserted: false },
        { offset: 35, start: 0, rate: 1, inserted: true },
      ] },
    ],
    notes: [
      { id: 'a', op: 'cut', text: 'keep\ncart', at: 29, start: 31 },
      { id: 'b', op: 'ai', text: 'overlay', at: 35 },
      { id: 'c', op: 'ai', text: 'volume', at: 0, scope: 'clip' },
    ],
  };
  const labels = { version: 'V3', whole: 'All', original: 'Source', unmapped: 'No match' };
  it('uses original filenames and full batch positions even after edits, rejection and appends', () => {
    const clip = (path: string): ReviewRow => ({ ...row, id: path, versions: [{ path, duration: 10 }] });
    const batch = [row, clip('other/cut.mp4'), clip('/folder/DEMO.mp4')];
    expect(reviewClipNumbers(batch.slice(0, 2))).toEqual([undefined, undefined]);
    expect(reviewClipNumbers(batch)).toEqual([1, undefined, 3]);
    batch[2].state = 'rejected';
    batch.push(clip('/later/demo.mp4'));
    expect(reviewClipNumbers(batch)).toEqual([1, undefined, 3, 4]);
    expect(reviewClipLabel(row, undefined, 'My title')).toBe('My title');
    expect(reviewClipLabel(row, 1, 'My title')).toBe('#1 · My title');
    expect(reviewCueSheet(row, { ...labels, clipNumber: 1 }, String, n => n.text)).toBe(
      '#1 · demo.mp4 · V3\n31 · Source 74 — keep cart\n35 · No match — overlay\nAll — volume',
    );
    expect(reviewName(row)).toBe('demo - v3');
    const composed = clip('A/café.mp4');
    const decomposed = clip('B/cafe\u0301.mp4');
    expect(reviewClipNumbers([composed, decomposed])).toEqual([1, 2]);
    expect(reviewClipLabel(decomposed, 2)).toBe('#2 · cafe\u0301.mp4');
  });
  it('cannot confuse a numbered clip with another literal filename', () => {
    const clips = ['a/001.mp4', 'b/001.mp4', 'c/#1 · 001.mp4', 'd/#3 · #1 · 001.mp4', 'unique.mp4']
      .map((path): ReviewRow => ({ ...row, id: path, versions: [{ path, duration: 10 }] }));
    const numbers = reviewClipNumbers(clips);
    const headers = clips.map((r, i) => reviewClipLabel(r, numbers[i]));
    expect(new Set(headers).size).toBe(clips.length);
    expect(numbers).toEqual([1, 2, 3, 4, undefined]);
    expect(headers[2]).toBe('#3 · #1 · 001.mp4');
    const titled = [clips[4], ...clips.slice(0, 2)];
    expect(reviewClipNumbers(titled, '#2 · 001.mp4')).toEqual([1, 2, 3]);
    expect(reviewClipNumbers(titled, '001.mp4')).toEqual([1, 2, 3]);
    expect(reviewClipNumbers(titled, 'Unique.mp4')).toEqual([undefined, 2, 3]);
    expect(headers[4]).toBe('unique.mp4');
  });
  it('uses the seek point, follows the correct branch and omits local directories', () => {
    expect(reviewCueSheet(row, labels, String, n => n.text)).toBe(
      'demo.mp4 · V3\n31 · Source 74 — keep cart\n35 · No match — overlay\nAll — volume',
    );
    expect(reviewTimeAt(row, 31, 2)).toBeNull();
  });
  it('does not manufacture a source time for a missing mapping or cyclic parent', () => {
    expect(reviewTimeAt({ ...row, selected: 2 }, 5, 0)).toBeNull();
    expect(reviewTimeAt({ ...row, versions: [...row.versions, { ...row.versions[1], parent: 4 }] }, 5, 0)).toBeNull();
  });
  it('does not duplicate the original time or lose zero', () => {
    expect(reviewNoteTime({ ...row.notes[0], proposal: { op: 'cut', start: 0 } })).toBe(0);
    expect(reviewCueSheet({ ...row, selected: 0 }, { ...labels, version: 'Source' }, String, n => n.text))
      .toContain('demo.mp4 · Source\n31 — keep cart');
  });
});

it('matches only valid corrections and annotations on the selected source clock', () => {
  const lines = [{ start: 2, end: 3, text: 'wrong' }, { start: 3, end: 4, text: 'market' }];
  const item = { path: 'a', duration: 4, stamp: 'a1', scan: { state: 'ready' as const, hints: [],
    analysis: { asr: 'ready' as const, frames: 120, audioSeconds: 4, faceChecks: 0, transcript: 'one' } },
    corrections: { 0: { original: 'wrong', key: 'one', text: '圣诞树' }, 1: { original: 'market', key: 'old', text: 'wrong' } },
    annotations: { 1: { original: 'market', text: '圣诞树' } } };
  const row: ReviewRow = { id: 'r', state: 'open', versions: [item], notes: [] };
  const batch = { id: 'b', round: 1, rows: [row] };
  const hits = findReviewLines('b', row, lines, '圣诞 树');
  expect(hits.map(h => [h.kind,h.start,h.end])).toEqual([['fixed',2,3],['memo',3,4]]);
  expect(findReviewLines('b', row, lines, 'wrong')).toEqual([]);
  expect(resolveSpan([batch], hits[0])).toBe(item);
  expect(validSpan(item, { ...hits[0], end: 2.01 })).toBe(false);
  for (const change of [{ stamp: 'old' }, { batch: 'other' }, { index: 1 }, { transcript: 'old' }])
    expect(resolveSpan([batch], { ...hits[0], ...change })).toBeUndefined();
  row.state = 'rejected';
  expect(resolveSpan([batch], hits[0])).toBeUndefined();
  expect(findReviewLines('b', row, lines, 'market')).toEqual([]);
});
