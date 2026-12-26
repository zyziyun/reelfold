import { describe, expect, it } from 'vitest';
import {
  asksForInsert,
  asksForVideo,
  asksToExclude,
  asksForPhoto,
  photoOptions,
  reviewName,
  selectedVersion,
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
