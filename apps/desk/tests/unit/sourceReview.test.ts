import { describe, expect, it } from 'vitest';
import {
  asksForPhoto,
  photoOptions,
  reviewFiles,
  selectedVersion,
  type ReviewRow,
} from '../../src/shared/sourceReview';

describe('reviewing footage', () => {
  it('distinguishes the hold duration from the playhead position', () => {
    expect(asksForPhoto('在这一帧盖几张照片')).toBe(true);
    expect(photoOptions('在第50秒把照片盖在左边')).toEqual({ side: 'left', seconds: 3, animate: true });
    expect(photoOptions('在第50秒右边叠图，静态停留两秒')).toEqual({ side: 'right', seconds: 2, animate: false });
    expect(photoOptions('add a photo at 15s for 1.5 seconds')).toEqual({ side: 'center', seconds: 1.5, animate: true });
  });
  it('replaces earlier versions only and respects a restored original', () => {
    const row = (id: string): ReviewRow => ({
      id,
      state: 'done',
      notes: [],
      versions: [id, id + '-1', id + '-2'].map((path) => ({ path, duration: 1 })),
    });
    const rows = [{ ...row('a'), selected: 0 }, row('b')];
    expect(selectedVersion(rows[0]).path).toBe('a');
    const before = ['intro', 'b-1', 'a', 'a-2', 'credits'];
    const after = reviewFiles(before, rows);
    expect(after).toEqual(['intro', 'a', 'b-2', 'credits']);
    expect(reviewFiles(after, rows)).toEqual(after);
    expect(reviewFiles(['other'], rows)).toEqual(['other', 'a', 'b-2']);
  });
});
