// Design tokens ("warm notebook", candidate C). The single place where colours are chosen: every role below is a
// step of a Radix Colors scale (theme/radix.ts), written to CSS custom properties on <html> by applyTheme. CSS and
// components use only var(--role); no literal colours outside theme/ (tests/unit/tokens.test.ts checks both).
//
// Sand neutrals (the warm grey closest to the logo's ink), Teal accent (Radix Teal 9 is 0.1 degrees from the logo
// teal), Red for "needs you" and danger, Amber for warnings, Grass for success. Light first; dark from the Radix dark
// scales. Text pairs are WCAG AA (contrast table in the tokens test).

import { blackA, dark, light, whiteA, type ScaleName } from './radix';

export type ThemeName = 'studio-dark' | 'notebook-light';
/** what Settings stores: a theme, or follow the system appearance */
export type ThemePref = ThemeName | 'system';
export type AccentName = 'teal' | 'red';

export interface Tokens {
  bg: string;
  sidebar: string;
  surface: string;
  surface2: string;
  surface3: string;
  surface4: string;
  border: string;
  borderStrong: string;
  text: string;
  textMuted: string;
  /** disabled controls only (WCAG 1.4.3 exempt); readable labels use textMuted */
  textFaint: string;
  iconFaint: string;
  accent: string;
  accentHover: string;
  /** text on the accent button */
  accentText: string;
  /** accent-coloured text: links, the active nav item */
  accentInk: string;
  accentSoft: string;
  accentSoft2: string;
  /** focus rings, progress fills, indicators (non-text, 3:1) */
  accentLine: string;
  highlight: string;
  /** running (text-safe) and its fill */
  run: string;
  runLine: string;
  /** needs you (text-safe), its dot / fill, its pill background */
  you: string;
  youSolid: string;
  youSoft: string;
  danger: string;
  dangerSolid: string;
  dangerSoft: string;
  ok: string;
  okSolid: string;
  okSoft: string;
  warn: string;
  warnSolid: string;
  warnSoft: string;
  /** the colour behind video and thumbnails, and text / icons drawn over video */
  media: string;
  onMedia: string;
  scrimBase: string;
  scrim: string;
  radius: string;
  radiusLg: string;
  font: string;
  fontDisplay: string;
  fontMono: string;
  shadow: string;
  shadowSm: string;
}

// UI: the system face (SF Pro on macOS), then the Chinese system faces. Display: the system serif (New York on macOS)
// for page titles at 24 and 32 px only, Songti for Chinese. Both ship with the OS: no webfont, no network.
const FONT = '-apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans SC", "Hiragino Sans GB", "Segoe UI", "Microsoft YaHei", sans-serif';
const DISPLAY = 'ui-serif, "New York", "Iowan Old Style", "Songti SC", "Noto Serif SC", Georgia, "Times New Roman", serif';
const MONO = '"SF Mono", ui-monospace, Menlo, Consolas, monospace';

type Step = [ScaleName, number];
const pick = (scales: typeof light | typeof dark, [s, n]: Step) => scales[s][n - 1];

// role -> [scale, step] per theme
const neutral: Record<ThemeName, Record<string, Step>> = {
  'notebook-light': {
    bg: ['sand', 2], sidebar: ['sand', 3], surface: ['sand', 1], surface2: ['sand', 3], surface3: ['sand', 4], surface4: ['sand', 5],
    border: ['sand', 6], borderStrong: ['sand', 7], text: ['sand', 12], textMuted: ['sand', 11], textFaint: ['sand', 10], iconFaint: ['sand', 9],
    run: ['teal', 12], runLine: ['teal', 11],
    you: ['red', 11], youSolid: ['red', 9], youSoft: ['red', 3],
    danger: ['red', 11], dangerSolid: ['red', 9], dangerSoft: ['red', 3],
    ok: ['grass', 11], okSolid: ['grass', 9], okSoft: ['grass', 3],
    warn: ['amber', 12], warnSolid: ['amber', 9], warnSoft: ['amber', 3],
  },
  'studio-dark': {
    bg: ['sand', 1], sidebar: ['sand', 2], surface: ['sand', 2], surface2: ['sand', 3], surface3: ['sand', 4], surface4: ['sand', 5],
    border: ['sand', 6], borderStrong: ['sand', 7], text: ['sand', 12], textMuted: ['sand', 11], textFaint: ['sand', 10], iconFaint: ['sand', 9],
    run: ['teal', 11], runLine: ['teal', 9],
    you: ['red', 11], youSolid: ['red', 9], youSoft: ['red', 3],
    danger: ['red', 11], dangerSolid: ['red', 9], dangerSoft: ['red', 3],
    ok: ['grass', 11], okSolid: ['grass', 9], okSoft: ['grass', 3],
    warn: ['amber', 11], warnSolid: ['amber', 9], warnSoft: ['amber', 3],
  },
};

const accents: Record<ThemeName, Record<AccentName, Record<string, Step>>> = {
  'notebook-light': {
    // dark text on Teal 9 (5.31:1) keeps the button the logo's own colour; white on Teal 9 is only 3.07:1
    teal: { accent: ['teal', 9], accentHover: ['teal', 10], accentText: ['sand', 12], accentInk: ['teal', 12], accentSoft: ['teal', 3], accentSoft2: ['teal', 4], accentLine: ['teal', 11] },
    red: { accent: ['red', 11], accentHover: ['red', 12], accentText: ['red', 1], accentInk: ['red', 11], accentSoft: ['red', 3], accentSoft2: ['red', 4], accentLine: ['red', 11] },
  },
  'studio-dark': {
    teal: { accent: ['teal', 9], accentHover: ['teal', 10], accentText: ['sand', 1], accentInk: ['teal', 11], accentSoft: ['teal', 3], accentSoft2: ['teal', 4], accentLine: ['teal', 9] },
    red: { accent: ['red', 9], accentHover: ['red', 10], accentText: ['sand', 1], accentInk: ['red', 11], accentSoft: ['red', 3], accentSoft2: ['red', 4], accentLine: ['red', 9] },
  },
};

// With the red accent, "needs you" moves to Amber so red never means two things.
const redAccentYou: Record<ThemeName, Record<string, Step>> = {
  'notebook-light': { you: ['amber', 12], youSolid: ['amber', 9], youSoft: ['amber', 3] },
  'studio-dark': { you: ['amber', 11], youSolid: ['amber', 9], youSoft: ['amber', 3] },
};

const isTheme = (t: string): t is ThemeName => t === 'studio-dark' || t === 'notebook-light';

export function tokens(theme: ThemeName = 'notebook-light', accent: AccentName = 'teal'): Tokens {
  const th: ThemeName = isTheme(theme) ? theme : 'notebook-light';
  const ac: AccentName = accent === 'red' ? 'red' : 'teal';
  const S = th === 'studio-dark' ? dark : light;
  const roles: Record<string, string> = {};
  const map = { ...neutral[th], ...accents[th][ac], ...(ac === 'red' ? redAccentYou[th] : {}) };
  for (const [k, v] of Object.entries(map)) roles[k] = pick(S, v);
  const scrimBase = dark.sand[0];
  return {
    ...(roles as unknown as Tokens),
    highlight: roles.accentSoft,
    media: dark.sand[0],
    onMedia: dark.sand[11],
    scrimBase,
    scrim: th === 'studio-dark' ? blackA[8] : blackA[5],
    radius: '8px',
    radiusLg: '12px',
    font: FONT,
    fontDisplay: DISPLAY,
    fontMono: MONO,
    shadow: th === 'studio-dark' ? `0 12px 32px ${blackA[5]}` : `0 8px 24px ${blackA[1]}`,
    shadowSm: th === 'studio-dark' ? `0 1px 2px ${blackA[4]}` : `0 1px 2px ${blackA[1]}`,
  };
}

/** Kept for older imports: the full token set per theme with the default accent. */
export const themes: Record<ThemeName, Tokens> = {
  'studio-dark': tokens('studio-dark'),
  'notebook-light': tokens('notebook-light'),
};

/** Fixed (theme-independent) colours: overlays on video, always-dark stages, category hues. */
export function fixedVars(): Record<string, string> {
  const v: Record<string, string> = {};
  blackA.forEach((c, i) => (v[`--black-a${i + 1}`] = c));
  whiteA.forEach((c, i) => (v[`--white-a${i + 1}`] = c));
  // stages that stay dark in both themes (recorder, agent log, full-screen player)
  v['--stage'] = dark.sand[0];
  v['--stage-2'] = dark.sand[2];
  v['--stage-3'] = dark.sand[4];
  v['--stage-text'] = dark.sand[11];
  v['--stage-muted'] = dark.sand[10];
  v['--stage-faint'] = dark.sand[8];
  v['--stage-line'] = whiteA[1];
  // category hues: step 9 solids (same in both themes), step 11 on dark stages
  for (const s of Object.keys(light) as ScaleName[]) {
    v[`--hue-${s}`] = light[s][8];
    v[`--hue-${s}-soft`] = light[s][4];
    v[`--hue-${s}-dk`] = dark[s][10];
  }
  return v;
}

const kebab = (s: string) => s.replace(/[A-Z]/g, (c) => '-' + c.toLowerCase()).replace(/(\d)/, '-$1');

/** 'system' resolves to the current macOS appearance */
export function resolveTheme(pref: string | undefined): ThemeName {
  if (pref === 'studio-dark' || pref === 'notebook-light') return pref;
  if (pref === 'system' && typeof window !== 'undefined' && window.matchMedia) return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'studio-dark' : 'notebook-light';
  return 'notebook-light';
}

export function applyTheme(name: ThemePref, root: HTMLElement = document.documentElement, accent: AccentName = 'teal') {
  const th = resolveTheme(name);
  const tk = tokens(th, accent);
  for (const [k, v] of Object.entries(tk)) root.style.setProperty(`--${kebab(k)}`, v);
  root.style.setProperty('--accent-on', tk.accentText);
  for (const [k, v] of Object.entries(fixedVars())) root.style.setProperty(k, v);
  root.dataset.theme = th;
  root.dataset.themePref = name;
  root.dataset.accent = accent;
  root.style.colorScheme = th === 'studio-dark' ? 'dark' : 'light';
}

// ---------------------------------------------------------------- contrast (WCAG 2.x), used by the tokens test
function lum(hex: string): number {
  const v = hex.replace('#', '');
  const c = [0, 2, 4].map((i) => parseInt(v.slice(i, i + 2), 16) / 255).map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}

export function contrast(a: string, b: string): number {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}
