// Open Graph / Twitter images, 1200x630 per language, rendered from the site design (paper, serif, the proof row).
// No app screenshot: the app UI is being redesigned, and the old one showed the AI chip, engine log and chat panel.
//   node scripts/og.mjs        -> public/og/{en,zh,fr,es}.png   (committed; re-run when the hero copy changes)
// Uses the installed Google Chrome through Playwright (no browser download) and the self-hosted fonts in public/fonts.
// Needs Node 23.6+ (imports the TypeScript dictionaries directly) and ImageMagick (`magick`) to shrink the PNGs.
import { createRequire } from 'node:module';
import { execSync, execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { en } from '../src/i18n/en.ts';
import { zh } from '../src/i18n/zh.ts';
import { fr } from '../src/i18n/fr.ts';
import { es } from '../src/i18n/es.ts';

let chromium;
try {
  ({ chromium } = await import('playwright'));
} catch {
  ({ chromium } = createRequire(execSync('npm root -g').toString().trim() + '/')('playwright'));
}

const ROOT = resolve(import.meta.dirname, '..');
const F = (f) => `file://${join(ROOT, 'public/fonts', f)}`;
const zhFont = JSON.parse(readFileSync(join(ROOT, 'src/data/zh-font.json'), 'utf8'));
const symbol = readFileSync(join(ROOT, 'assets/brand/symbol-on-light.svg'), 'utf8');
const OUT = join(ROOT, 'public/og');
// the same repo counts as the site's proof row (src/lib/facts.ts)
const PLATFORMS = JSON.parse(readFileSync(join(ROOT, 'src/data/platforms.json'), 'utf8')).platforms.length;
const MUSIC = JSON.parse(readFileSync(join(ROOT, '../../lib/vstudio/music_library.json'), 'utf8')).tracks.length;
const fill = (s) => s.replace('{platforms}', String(PLATFORMS)).replace('{music}', String(MUSIC));
mkdirSync(OUT, { recursive: true });

const page = (lang, c) => {
  const zhl = lang === 'zh';
  const facts = c.proof.items.slice(0, 4).map((x) => ({ v: fill(x.v), l: x.l }));
  return `<!doctype html><html lang="${lang}"><head><meta charset="utf-8"><style>
@font-face{font-family:IS;src:url(${F('newsreader-latin-opsz-normal.woff2')})}
@font-face{font-family:IS;font-style:italic;src:url(${F('newsreader-latin-opsz-italic.woff2')})}
@font-face{font-family:Inter;font-weight:100 900;src:url(${F('inter-latin-wght-normal.woff2')})}
@font-face{font-family:NS;font-weight:600;src:url(${F(zhFont.core)}),url(${F(zhFont.extra)})}
*{box-sizing:border-box}html,body{margin:0}
body{width:1200px;height:630px;overflow:hidden;background:#F4F0E8;color:#1C1A17;font-family:Inter,'PingFang SC',sans-serif;position:relative}
.logo{position:absolute;left:72px;top:60px;display:flex;align-items:center;gap:12px;font:600 26px/1 Inter,'PingFang SC',sans-serif}
.logo svg{width:44px;height:auto}
.logo .zhn{display:flex;align-items:center;gap:12px;color:#78716c;font:600 23px/1 'PingFang SC',sans-serif;letter-spacing:.04em}
.logo .zhn:before{content:"";width:1.5px;height:22px;background:currentColor;opacity:.55}
.eyebrow{position:absolute;left:72px;top:150px;width:540px;font:500 13px/1.4 Inter,'PingFang SC';letter-spacing:.1em;text-transform:uppercase;color:#6B6359}
h1{position:absolute;left:68px;top:188px;margin:0;width:540px;font:400 ${lang === 'en' ? 76 : 64}px/1 IS,serif;letter-spacing:-.025em}
h1 em{font-style:italic}
.zh h1{width:600px;font:600 ${[...c.hero.h1a].length > 6 ? 62 : 84}px/1.18 NS,'Songti SC',serif;letter-spacing:.02em}
.zh h1 .ph{display:inline-block}
.zh h1 em{font-style:normal;color:#0A7266}
.fine{position:absolute;left:72px;bottom:58px;font:400 18px/1.4 Inter,'PingFang SC';color:#4F4943}
.fine b{color:#0A7266;font-weight:600}
.facts{position:absolute;left:690px;top:96px;width:440px;margin:0;padding:0;list-style:none;border-top:1.5px solid #1C1A17}
.facts li{display:flex;flex-direction:column;gap:8px;padding:16px 0;border-bottom:1px solid rgba(28,26,23,.13)}
.facts b{font:400 42px/1 IS,'Noto Serif SC',serif;letter-spacing:-.02em;color:#1C1A17;white-space:nowrap}
.facts li:first-child b{color:#0A7266}
.facts span{font:400 16px/1.35 Inter,'PingFang SC';color:#4F4943}
.zh .facts b{font:600 38px/1 NS,'Songti SC',serif}
</style></head><body class="${zhl ? 'zh' : ''}">
<div class="logo">${symbol.replace(/<svg /, '<svg aria-hidden="true" ')}<span style="letter-spacing:-.02em">reelfold</span><span class="zhn">千剪</span></div>
<div class="eyebrow">${c.hero.eyebrow}</div>
<h1>${zhl ? c.hero.h1a.split(/(?<=、)/).map((p) => `<span class="ph">${p}</span>`).join('') : c.hero.h1a}<br><em>${c.hero.h1b}</em></h1>
<div class="fine"><b>MIT</b> · github.com/zyziyun/reelfold</div>
<ul class="facts">${facts.map((f) => `<li><b>${f.v}</b><span>${f.l}</span></li>`).join('')}</ul>
</body></html>`;
};

const browser = await chromium.launch({ channel: 'chrome' });
const p = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
for (const [lang, c] of Object.entries({ en, zh, fr, es })) {
  const tmp = join(OUT, `.${lang}.html`);
  writeFileSync(tmp, page(lang, c));
  await p.goto(`file://${tmp}`);
  await p.evaluate(() => document.fonts.ready);
  await p.waitForTimeout(300);
  const png = join(OUT, `${lang}.png`);
  await p.screenshot({ path: png });
  execFileSync('magick', [png, '-colors', '256', '-define', 'png:compression-level=9', png]);
  execFileSync('rm', [tmp]);
  console.log(png, (readFileSync(png).length / 1024).toFixed(0) + ' KB');
}
await browser.close();
