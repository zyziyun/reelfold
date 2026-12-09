// The "warm notebook" tokens: every role is a Radix step, text pairs pass WCAG AA in both themes and both accents,
// and the renderer has no literal colours or font sizes outside theme/ (with a short list of stated exceptions).
import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { contrast, tokens, type AccentName, type ThemeName } from '../../src/renderer/src/theme/tokens';
import { blackA, dark, light, whiteA } from '../../src/renderer/src/theme/radix';

const THEMES: ThemeName[] = ['notebook-light', 'studio-dark'];
const ACCENTS: AccentName[] = ['teal', 'red'];
const SRC = path.resolve(import.meta.dirname, '../../src/renderer/src');

// [label, foreground role, background role, minimum]
const PAIRS: [string, string, string, number][] = [
  ['body text', 'text', 'bg', 7],
  ['body text on card', 'text', 'surface', 7],
  ['body text on sidebar', 'text', 'sidebar', 7],
  ['body text on selected row', 'text', 'surface3', 7],
  ['secondary text', 'textMuted', 'bg', 4.5],
  ['secondary text on card', 'textMuted', 'surface', 4.5],
  ['secondary text on sidebar', 'textMuted', 'sidebar', 4.5],
  ['secondary text on hover / input', 'textMuted', 'surface2', 4.5],
  ['secondary text on selected row', 'textMuted', 'surface3', 4.5],
  ['primary button text', 'accentText', 'accent', 4.5],
  ['primary button text, hover', 'accentText', 'accentHover', 4.5],
  ['accent text (links, active nav)', 'accentInk', 'bg', 4.5],
  ['accent text on card', 'accentInk', 'surface', 4.5],
  ['accent text on accent-soft', 'accentInk', 'accentSoft', 4.5],
  ['needs-you text', 'you', 'bg', 4.5],
  ['needs-you text on its pill', 'you', 'youSoft', 4.5],
  ['running text', 'run', 'bg', 4.5],
  ['danger text', 'danger', 'bg', 4.5],
  ['danger text on its pill', 'danger', 'dangerSoft', 4.5],
  ['success text', 'ok', 'bg', 4.5],
  ['success text on its pill', 'ok', 'okSoft', 4.5],
  ['warning text', 'warn', 'bg', 4.5],
  ['warning text on its pill', 'warn', 'warnSoft', 4.5],
  ['focus ring / progress (non-text)', 'accentLine', 'bg', 3],
  ['disabled text (exempt, 1.4.3)', 'textFaint', 'surface3', 3],
];

describe('tokens', () => {
  it('text pairs meet WCAG AA in both themes and both accents', () => {
    for (const th of THEMES)
      for (const ac of ACCENTS) {
        const k = tokens(th, ac) as unknown as Record<string, string>;
        for (const [label, fg, bg, min] of PAIRS) expect(contrast(k[fg], k[bg]), `${th}/${ac} ${label}`).toBeGreaterThanOrEqual(min);
      }
  });

  it('every colour role is a Radix Colors step', () => {
    const steps = new Set([...Object.values(light), ...Object.values(dark)].flat().map((c) => c.toLowerCase()));
    for (const c of [...blackA, ...whiteA]) steps.add(c);
    const nonColour = new Set(['radius', 'radiusLg', 'font', 'fontDisplay', 'fontMono', 'shadow', 'shadowSm']);
    for (const th of THEMES)
      for (const ac of ACCENTS)
        for (const [k, v] of Object.entries(tokens(th, ac))) if (!nonColour.has(k)) expect(steps.has(v.toLowerCase()), `${th}/${ac} ${k} = ${v}`).toBe(true);
  });

  it('light is the default theme', () => {
    expect(tokens().bg).toBe(light.sand[1]);
  });
});

// Literal colours allowed only for things that are not UI chrome: the creator's own video colours (captions,
// watermark, text effects: they must match what the engine renders), platform and service brand marks, and an SVG
// mask. Everything else uses var(--role).
const COLOUR_EXCEPTIONS: Record<string, string> = {
  'settings/Watermark.tsx': 'watermark colours the creator picks for her video',
  'v4/OutputEditor.tsx': 'caption / effect colour input of the video',
  'v4/Player.tsx': 'caption and text-effect colours drawn as in the video',
  'v4/ClipInfo.tsx': 'caption style values sent to the engine',
  'v4/chat/cards.tsx': 'caption and effect colours the creator picks',
  'components/Brand.tsx': 'SVG mask (luminance values, not colours on screen)',
  'v4/PlatformIcon.tsx': 'platform brand marks',
  'create/CreatePlan.tsx': 'platform brand marks',
};

function walk(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(path.join(dir, e.name)) : [path.join(dir, e.name)]));
}

describe('renderer styles', () => {
  // the phone web app (src/remote) follows the same rules: colours only from the tokens, the same type scale
  const files = [...walk(SRC), ...walk(path.resolve(SRC, '../../remote'))].filter((f) => /\.(css|tsx?)$/.test(f) && !f.includes(`${path.sep}theme${path.sep}`) && !f.includes(`${path.sep}i18n${path.sep}`));
  it('use colour tokens, never literal colours', () => {
    const bad: string[] = [];
    for (const f of files) {
      const rel = path.relative(SRC, f).split(path.sep).join('/');
      if (COLOUR_EXCEPTIONS[rel]) continue;
      fs.readFileSync(f, 'utf8')
        .split('\n')
        .forEach((line, i) => {
          if (line.includes('palette exception')) return;
          const code = line.replace(/\/\/.*$/, '');
          if (/(?<![\w&-])#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?(?![\w-])|rgba?\(|hsla?\(/.test(code)) bad.push(`${rel}:${i + 1}`);
        });
    }
    expect(bad).toEqual([]);
  });

  it('use the type scale, never literal font sizes in CSS', () => {
    const bad: string[] = [];
    for (const f of files.filter((x) => x.endsWith('.css')))
      fs.readFileSync(f, 'utf8')
        .split('\n')
        .forEach((line, i) => {
          if (/font-size:\s*[\d.]+px/.test(line)) bad.push(`${path.relative(SRC, f)}:${i + 1}`);
        });
    expect(bad).toEqual([]);
  });
});
