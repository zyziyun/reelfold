import { describe, expect, it } from 'vitest';
import { change, rhythm } from '../../src/renderer/src/lib/reference';

describe('local reference pacing', () => {
  const a = new Uint8ClampedArray([255,0,0,255,0,255,0,255]);
  it('distinguishes a cut from shuffling the same colours', () => {
    expect(change(a,a)).toBe(false);
    expect(change(a,new Uint8ClampedArray([0,255,0,255,255,0,0,255]))).toBe(false);
    expect(change(a,new Uint8ClampedArray([0,0,255,255,0,0,255,255]))).toBe(true);
  });
  it('coalesces nearby edges and ignores end flashes', () => {
    expect(rhythm(8,[0.25,1,1.25,3,6,7.99])).toEqual({duration:8,median:2,cuts:[1,3,6]});
    expect(rhythm(3,[])).toEqual({duration:3,median:3,cuts:[]});
  });
});
