// The clip editor's player while the original plays with the edit applied (cuts, speed): it says the edit's length and
// the moment in the edit, not the file's (the judging pass saw 0:19 after an edit made the clip 0:17).
import { describe, expect, it } from 'vitest';
import { keptSeconds, keptTime, segments } from '../../src/renderer/src/lib/transcript';

describe('edited length', () => {
  const keep = segments(19, [{ start: 4, end: 6 }]); // 2 s cut out of 19 s
  it('the edit is 17 s, at 1.1x speed about 15.5 s', () => {
    expect(keptSeconds(keep)).toBeCloseTo(17);
    expect(keptSeconds(keep) / 1.1).toBeCloseTo(15.45, 1);
  });
  it('maps a moment of the file into the edit', () => {
    expect(keptTime(keep, 3)).toBeCloseTo(3);
    expect(keptTime(keep, 5)).toBeCloseTo(4); // inside the cut: where the cut joins
    expect(keptTime(keep, 10)).toBeCloseTo(8);
    expect(keptTime(keep, 19)).toBeCloseTo(17);
    expect(keptTime(keep, 10, 2)).toBeCloseTo(4);
  });
});
