import { expect, it } from 'vitest';
import { reviewable, reviewedFiles } from '../../src/renderer/src/v4/reviewDraft';
import type { ReviewRow } from '../../src/shared/sourceReview';

it('includes the media picker formats but leaves scripts and audio in the draft', () => {
  expect(['A.HEIC', 'B.heif', 'C.mOv', 'D.MP4', 'E.jpg', 'F.webP', 'G.txt', 'H.wav', 'J.mp4.pdf'].filter(reviewable))
    .toEqual(['A.HEIC', 'B.heif', 'C.mOv', 'D.MP4', 'E.jpg', 'F.webP']);
});

it('carries forward selected renders only, preserving order and unrelated files across passes', () => {
  const row = (id: string, state: ReviewRow['state'], selected?: number): ReviewRow => ({
    id, state, selected, notes: [],
    versions: [id, id + '-1', id + '-2'].map((path) => ({ path, duration: 1 })),
  });
  const draft = ['music', 'a', 'b-1', 'c', 'd-2', 'script', 'a-1'];
  const rows = [row('a', 'done'), row('b', 'done', 0), row('c', 'rejected'), row('d', 'rejected'), row('e', 'done', 1)];
  const next = reviewedFiles(draft, rows);
  expect(next).toEqual(['music', 'a-2', 'b', 'script', 'e-1']);
  expect(reviewedFiles(next, rows)).toEqual(next);
});
