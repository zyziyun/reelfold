// Reelfold favicon set + Open Graph image from the brand files in assets/brand
// (brand D1 Refold; masters in the private design workspace).
//   node scripts/brand.mjs
// Writes (committed): public/favicon.svg, public/favicon.ico (16/32/48), public/apple-touch-icon.png (180),
// public/icon-192.png, public/icon-512.png, public/site.webmanifest.
// Needs rsvg-convert + magick (Homebrew).
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const ROOT = path.resolve(import.meta.dirname, '..');
const A = path.join(ROOT, 'assets/brand');
const P = path.join(ROOT, 'public');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'reelfold-site-'));
const read = (f) => fs.readFileSync(path.join(A, f), 'utf8');

// Brand D1 tiles (Tailwind stone-800/900 + teal-400), generated with the desk icons:
//   icon-windows-256.svg  rounded tile, 192 / 512 px
//   icon-small.svg        same tile, larger glyph with wider gaps: favicon 16-48 px
//   icon-square.svg       full-bleed square (iOS masks the corners itself): apple-touch-icon
const tile = read('icon-windows-256.svg');
const tileSmall = read('icon-small.svg');
const square = read('icon-square.svg');

fs.writeFileSync(path.join(P, 'favicon.svg'), tileSmall);
const png = (svg, size, out) => {
  const f = path.join(tmp, `${path.basename(out)}.svg`);
  fs.writeFileSync(f, svg);
  execFileSync('rsvg-convert', ['-w', String(size), '-h', String(size), '-o', out, f]);
  return out;
};
const ico = [16, 32, 48].map((s) => png(tileSmall, s, path.join(tmp, `f${s}.png`)));
execFileSync('magick', [...ico, path.join(P, 'favicon.ico')]);
png(square, 180, path.join(P, 'apple-touch-icon.png'));
png(tile, 192, path.join(P, 'icon-192.png'));
png(tile, 512, path.join(P, 'icon-512.png'));
fs.writeFileSync(
  path.join(P, 'site.webmanifest'),
  JSON.stringify(
    {
      name: 'Reelfold',
      short_name: 'Reelfold',
      icons: [
        { src: '/icon-192.png', sizes: '192x192', type: 'image/png' },
        { src: '/icon-512.png', sizes: '512x512', type: 'image/png' },
      ],
      theme_color: '#F4F0E8',
      background_color: '#F4F0E8',
      display: 'browser',
    },
    null,
    2,
  ) + '\n',
);

// Open Graph images (1200x630 per language) are made by scripts/og.mjs from the site design.

fs.rmSync(tmp, { recursive: true, force: true });
console.log('brand assets written to public/');
