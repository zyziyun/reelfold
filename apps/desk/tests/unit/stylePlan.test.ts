import { expect, test } from 'vitest';
import { diagram, planStyle, styles } from '../../src/renderer/src/lib/stylePlan';
const doc = { duration: 55, title: 'Test', cuts: [], trim: null, words: [], effects: [], captions: [] };
test('keeps both sides verbatim, no sequence from filler words', () => {
  expect(diagram('不是速度，而是底气')?.items.join('')).toBe('不是速度，而是底气');
  expect(diagram('然后去看 然后我觉得')).toBeNull();
  expect(diagram('First record, then edit, finally share')?.items).toHaveLength(3);
});
test('plans avoid cuts, occupied ranges and trimmed time across all styles', () => {
  for (const style of styles) {
    const plan = planStyle(
      {
        ...doc,
        trim: { start: 2, end: 49 },
        cuts: [{ start: 7, end: 10, index: 0 }],
        effects: [{ start: 15, end: 19, id: 'a', effect: 'badge', params: {} }],
      },
      style,
      true,
      'Title',
    );
    expect(plan.length).toBeGreaterThan(0);
    plan.forEach((x, i) => {
      expect(x.start).toBeGreaterThanOrEqual(plan[i - 1]?.end ?? 2);
      expect(x.end).toBeLessThanOrEqual(49);
      expect((x.end <= 7 || x.start >= 10) && (x.end <= 15 || x.start >= 19)).toBe(true);
      expect(x.effect).not.toBe('explanation-card');
    });
  }
});
test('uses source words, respects deleted captions and handles tiny sources', () => {
  const words = [
    { w: '首先录制', t: 1, te: 2 },
    { w: '然后剪辑', t: 2, te: 3 },
  ];
  const plan = planStyle({ ...doc, words }, styles[0], false, '步骤');
  expect(plan[0].params.items).toEqual(['首先录制', '然后剪辑']);
  expect(
    planStyle(
      { ...doc, words, captions: [{ id: 'a', start: 1, end: 3, text: '首先录制然后剪辑', removed: true }] },
      styles[0],
      false,
      '步骤',
    ).some((x) => x.params.items),
  ).toBe(false);
  expect(planStyle({ ...doc, duration: 0.4 }, styles[1], false, '')).toEqual([]);
});

test('distinct render layers, selected inserts win over styling and never overlap a cut', () => {
  const openings = styles.map((s) => planStyle(doc, s, false, 'An example')[0].effect);
  expect(new Set(openings).size).toBe(styles.length);
  const insert = { effect: 'media-insert', start: 3, end: 6, params: { file: 'demo.png' } };
  for (const s of styles) {
    const plan = planStyle(doc, s, true, 'A', [insert, insert]);
    expect(plan.filter((x) => x.effect === 'media-insert')).toHaveLength(1);
    expect(
      planStyle({ ...doc, cuts: [{ index: 0, start: 5, end: 8 }] }, s, true, 'A', [insert]).some((x) => x.effect === 'media-insert'),
    ).toBe(false);
  }
});

test('measured reference pace affects camera positions and can be reset', () => {
  const rhythm = (pace?:number) => planStyle(doc,styles[5],false,'',[],pace).map(x => x.start);
  expect(rhythm(5)[1]-rhythm(5)[0]).toBeCloseTo(10);
  expect(rhythm(5).length).toBeGreaterThan(rhythm().length);
  expect(rhythm(NaN)).toEqual(rhythm());
});
