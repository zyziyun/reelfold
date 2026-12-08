import { describe, expect, it } from 'vitest';
import { autoZoom, defaultWindowSize, fitSaved, planWindow, remember, type DisplayLike } from '../../src/main/windowState';

// work areas: the screen minus the macOS menu bar (and a Dock at the bottom on the laptop)
const disp = (id: number, x: number, y: number, width: number, height: number): DisplayLike => ({ id, workArea: { x, y, width, height } });
const MBA13 = disp(1, 0, 25, 1470, 831);
const S1280 = disp(2, 0, 25, 1280, 775);
const S1440 = disp(3, 0, 25, 1440, 875);
const S1728 = disp(4, 0, 38, 1728, 1079);
const S2560 = disp(5, 0, 25, 2560, 1415);

describe('default window size', () => {
  it('is 85 % x 88 % of the work area, clamped, and never larger than it', () => {
    expect(defaultWindowSize(S1280.workArea)).toEqual({ width: 1280, height: 775 });
    expect(defaultWindowSize(S1440.workArea)).toEqual({ width: 1280, height: 800 });
    expect(defaultWindowSize(MBA13.workArea)).toEqual({ width: 1280, height: 800 });
    expect(defaultWindowSize(S1728.workArea)).toEqual({ width: 1469, height: 950 });
    expect(defaultWindowSize(S2560.workArea)).toEqual({ width: 1920, height: 1200 });
    expect(defaultWindowSize({ width: 3840, height: 2135 })).toEqual({ width: 1920, height: 1200 });
    expect(defaultWindowSize({ width: 1024, height: 640 })).toEqual({ width: 1024, height: 640 });
  });
});

describe('zoom on big screens', () => {
  it('is 1 up to 1600 px, 1.1 at 1920, 1.25 at 2400 and wider', () => {
    expect(autoZoom(1280)).toBe(1);
    expect(autoZoom(1600)).toBe(1);
    expect(autoZoom(1728)).toBe(1.04);
    expect(autoZoom(1920)).toBe(1.1);
    expect(autoZoom(2160)).toBe(1.18);
    expect(autoZoom(2400)).toBe(1.25);
    expect(autoZoom(2560)).toBe(1.25);
    expect(autoZoom(5120)).toBe(1.25);
    expect(autoZoom(Number.NaN)).toBe(1);
  });
});

describe('saved bounds', () => {
  it('come back on a connected display, shrunk into its work area', () => {
    expect(fitSaved({ x: 100, y: 60, width: 1600, height: 1000 }, [S2560])).toEqual({ bounds: { x: 100, y: 60, width: 1600, height: 1000 }, display: S2560 });
    // saved on the big screen, now only the laptop's: too far off it -> null; partly on it -> pulled in and shrunk
    expect(fitSaved({ x: 1800, y: 600, width: 1600, height: 1000 }, [S1440])).toBeNull();
    expect(fitSaved({ x: 200, y: 100, width: 1900, height: 1200 }, [S1440])).toEqual({ bounds: { x: 0, y: 25, width: 1440, height: 875 }, display: S1440 });
  });

  it('on a display that is gone, or with the title bar off screen, are dropped', () => {
    const right = disp(9, 2560, 0, 1920, 1080);
    expect(fitSaved({ x: 2700, y: 100, width: 1400, height: 900 }, [S2560])).toBeNull();
    expect(fitSaved({ x: 2700, y: 100, width: 1400, height: 900 }, [S2560, right])?.display.id).toBe(9);
    expect(fitSaved({ x: 100, y: -500, width: 1400, height: 900 }, [S2560])).toBeNull();
    expect(fitSaved({ x: 0, y: 0, width: Number.NaN, height: 10 } as never, [S2560])).toBeNull();
  });

  it('plan: the default centred on the primary display, else where she left it, with her own zoom', () => {
    const first = planWindow(null, [S2560], S2560);
    expect(first).toEqual({ bounds: { x: 320, y: 133, width: 1920, height: 1200 }, maximized: false, zoom: 1.25, zoomIsHers: false, displayId: 5 });
    const s1 = remember(null, 5, { bounds: { x: 40, y: 40, width: 1700, height: 1100 }, maximized: true, zoom: 1.1 });
    expect(planWindow(s1, [S2560], S2560)).toEqual({ bounds: { x: 40, y: 40, width: 1700, height: 1100 }, maximized: true, zoom: 1.1, zoomIsHers: true, displayId: 5 });
    // back to the default zoom: forgotten
    const s2 = remember(s1, 5, { bounds: { x: 40, y: 40, width: 1700, height: 1100 }, maximized: false, zoom: null });
    expect(planWindow(s2, [S2560], S2560).zoom).toBe(1.25);
    // the big screen unplugged: the laptop's default, its own zoom
    const lap = planWindow(s1, [MBA13], MBA13);
    expect(lap).toEqual({ bounds: { x: 95, y: 41, width: 1280, height: 800 }, maximized: false, zoom: 1, zoomIsHers: false, displayId: 1 });
    // per display: the laptop's saved place does not replace the big screen's
    const s3 = remember(s1, 1, { bounds: { x: 0, y: 25, width: 1300, height: 800 }, maximized: false, zoom: null });
    expect(Object.keys(s3.displays).sort()).toEqual(['1', '5']);
    expect(s3.last).toBe('1');
  });
});
