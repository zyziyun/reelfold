import { expect, it } from 'vitest';
import { picturePoint } from '../../src/renderer/src/v4/FacePick';
import { liveLine } from '../../src/renderer/src/lib/liveStatus';
import { itemPipeline } from '../../src/renderer/src/lib/pipeline';
import type { HistoryItem } from '../../src/shared/v02';

it('normalizes clicks and excludes letterbox bars', () => {
  expect(picturePoint(25, 50, 100, 100, 200, 100)).toEqual([0.25, 0.5]);
  expect(picturePoint(25, 10, 100, 100, 200, 100)).toBeNull();
  expect(picturePoint(5, 50, 100, 100, 100, 200)).toBeNull();
});
it('does not present a running file at 100% as a finished project', () => {
  const i = { status: 'in-progress', live: { state: 'running', stage: 'asr', progress: 1, heartbeat: 100 } } as HistoryItem;
  expect(itemPipeline(i).progress).toBeNull();
  expect(liveLine(i.live, 230)).toMatchObject({ stale: true, pct: null });
});
