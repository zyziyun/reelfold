import { expect, it } from 'vitest';
import { PosterQueue } from '../../src/renderer/src/lib/posterQueue';

it('releases decoders, cancels off-screen requests and tolerates repeated cleanup', () => {
  const q = new PosterQueue(2);
  const started: number[] = [];
  const stop = Array.from({ length: 10 }, (_, i) => q.request(() => started.push(i)));
  expect(started).toEqual([0, 1]);
  stop[2]();
  stop[1]();
  stop[1]();
  expect(started).toEqual([0, 1, 3]);
  stop.forEach(cancel => cancel());
  expect(started).toEqual([0, 1, 3, 4, 5, 6, 7, 8, 9]);
  q.request(() => started.push(10))();
  expect(started.at(-1)).toBe(10);
});
