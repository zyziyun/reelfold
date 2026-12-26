// Regenerate THIRD_PARTY_LICENSES.md from the pins: Python packages (packaging/requirements/*.txt, licences from
// PyPI metadata), ffmpeg + its libraries (packaging/ffmpeg/*.json, conda-forge licence fields), first-run assets
// (packaging/assets.json) and the npm runtime dependencies. The licence *texts* ship inside the app under
// resources/runtime/licenses (collected by bundle.mjs) and Electron's LICENSES.chromium.html.
//   node scripts/runtime/licenses.mjs
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { CACHE, readLock, ROOT } from './common.mjs';

// node_modules may be hoisted to the monorepo root (npm workspaces)
const pkgOf = (n) => JSON.parse(fs.readFileSync(createRequire(path.join(ROOT, 'package.json')).resolve(`${n}/package.json`), 'utf8'));

const lock = readLock();
const targets = Object.keys(lock.targets);
const pkgJson = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));

async function pypiLicence(name, version) {
  const f = path.join(CACHE, 'pypi', `${name}-${version}.json`);
  let d;
  if (fs.existsSync(f)) d = JSON.parse(fs.readFileSync(f, 'utf8'));
  else {
    const r = await fetch(`https://pypi.org/pypi/${name}/${version}/json`);
    d = r.ok ? (await r.json()).info : {};
    fs.mkdirSync(path.dirname(f), { recursive: true });
    fs.writeFileSync(f, JSON.stringify({ license_expression: d.license_expression, license: d.license, classifiers: d.classifiers, home_page: d.home_page, project_urls: d.project_urls }));
  }
  const cls = (d.classifiers ?? []).filter((c) => c.startsWith('License ::')).map((c) => c.split(' :: ').pop());
  const lic = d.license_expression || (cls.length ? cls.join(' / ') : (d.license ?? '').split('\n')[0].slice(0, 60)) || 'see package';
  const url = d.project_urls?.Source || d.project_urls?.Homepage || d.home_page || `https://pypi.org/project/${name}/`;
  return { lic, url };
}

const py = new Map();
for (const t of targets) {
  const txt = fs.readFileSync(path.join(ROOT, 'packaging', 'requirements', `${t}.txt`), 'utf8');
  for (const m of txt.matchAll(/^([A-Za-z0-9_.-]+)==([^\s;\\]+)/gm)) {
    const k = `${m[1]}==${m[2]}`;
    if (!py.has(k)) py.set(k, { name: m[1], version: m[2], targets: [] });
    py.get(k).targets.push(t);
  }
  // direct-URL wheels (spaCy's en_core_web_sm from its GitHub release): name-version from the wheel file name
  for (const m of txt.matchAll(/^([A-Za-z0-9_.-]+) @ (\S+\/([A-Za-z0-9_.]+)-([0-9][^-]*)-[^/\s]+\.whl)/gm)) {
    const k = `${m[1]}==${m[4]}`;
    if (!py.has(k)) py.set(k, { name: m[1], version: m[4], targets: [], url: m[2] });
    py.get(k).targets.push(t);
  }
}
// not on PyPI: their licence from the project itself
const NOT_ON_PYPI = { 'en-core-web-sm': { lic: 'MIT', url: 'https://github.com/explosion/spacy-models' } };
const pyRows = [];
for (const p of [...py.values()].sort((a, b) => a.name.localeCompare(b.name))) {
  const { lic, url } = NOT_ON_PYPI[p.name] ?? (await pypiLicence(p.name, p.version));
  pyRows.push(`| ${p.name} | ${p.version} | ${lic.replaceAll('|', '/')} | ${p.targets.length === targets.length ? 'all' : p.targets.join(', ')} | ${url} |`);
}

const ff = new Map();
for (const t of targets) {
  for (const p of JSON.parse(fs.readFileSync(path.join(ROOT, 'packaging', 'ffmpeg', `${t}.json`), 'utf8'))) {
    const k = `${p.name}`;
    if (!ff.has(k)) ff.set(k, { ...p, targets: [] });
    ff.get(k).targets.push(t);
  }
}
const ffRows = [...ff.values()]
  .sort((a, b) => a.name.localeCompare(b.name))
  .map((p) => `| ${p.name} | ${p.version} | ${p.license ?? '?'} | ${p.targets.length === targets.length ? 'all' : p.targets.join(', ')} | https://github.com/conda-forge/${p.name.replace(/^lib(?=(zlib|ffi|iconv|intl|glib|xml2))/, '')}-feedstock |`);

const assets = JSON.parse(fs.readFileSync(path.join(ROOT, 'packaging', 'assets.json'), 'utf8'));
const assetRows = assets.groups.map((g) => `| ${g.id} | ${(g.targets ?? ['all']).join(', ')} | ${g.licence} | ${new URL(g.files[0].url).host} |`);

// npm code that ships: runtime + optional dependencies with their whole dependency closure (electron-updater's
// builder-util-runtime, js-yaml, semver, lazy-val …; node-pty's native addon, unpacked from the asar), plus the
// devDependencies the renderer bundle inlines (Vite bundles them into out/renderer).
const BUNDLED_DEV = ['react', 'react-dom', 'scheduler', '@xterm/xterm'];
const licenceOf = (p) => (typeof p.license === 'string' ? p.license : p.license?.type) ?? (p.licenses ?? []).map((l) => l.type ?? l).join(' OR ') ?? '?';
function closure(names) {
  const seen = new Map();
  const visit = (name, from) => {
    let file;
    try {
      file = createRequire(path.join(from, 'package.json')).resolve(`${name}/package.json`);
    } catch {
      return; // optional dependency not installed on this platform
    }
    const p = JSON.parse(fs.readFileSync(file, 'utf8'));
    const key = `${p.name}@${p.version}`;
    if (seen.has(key)) return;
    seen.set(key, { name: p.name, version: p.version, license: licenceOf(p) || '?', repo: typeof p.repository === 'string' ? p.repository : p.repository?.url });
    for (const d of Object.keys(p.dependencies ?? {})) visit(d, path.dirname(file));
  };
  for (const n of names) visit(n, ROOT);
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
}
const repoUrl = (r, name) => {
  if (!r) return `https://www.npmjs.com/package/${name}`;
  const u = r
    .replace(/^git\+/, '')
    .replace(/^(ssh:\/\/)?git@github\.com[:/]/, 'https://github.com/')
    .replace(/^git:\/\//, 'https://')
    .replace(/^github:/, 'https://github.com/')
    .replace(/\.git$/, '');
  return /^[\w.-]+\/[\w.-]+$/.test(u) ? `https://github.com/${u}` : u;
};
const npmRows = closure([...Object.keys(pkgJson.dependencies ?? {}), ...Object.keys(pkgJson.optionalDependencies ?? {}), ...BUNDLED_DEV])
  .filter((p) => p.name !== 'react' && p.name !== 'react-dom')
  .map((p) => `| ${p.name} | ${p.version} | ${p.license} | ${repoUrl(p.repo, p.name)} |`);
const electronVersion = pkgOf('electron').version;

const md = `# Third-party software in Reelfold

Reelfold (built on the Reelfold engine, the \`vstudio\` library in this repository) is distributed with, or downloads on first run, the components below. Each keeps its own
licence. Licence texts ship inside the app: \`resources/runtime/licenses/\` (Python packages, ffmpeg and its
libraries, video-studio), \`LICENSES.chromium.html\` and \`LICENSE.electron.txt\` next to the executable (Electron /
Chromium / Node.js). This file is generated by \`scripts/runtime/licenses.mjs\` from the pins in \`packaging/\`.

## Application shell

| Component | Version | Licence | Source |
|---|---|---|---|
| Electron (incl. Chromium, Node.js, V8, ffmpeg-for-media-playback) | ${electronVersion} | MIT; Chromium BSD-3-Clause + third-party (LICENSES.chromium.html) | https://github.com/electron/electron |
| React, React DOM | ${pkgOf('react').version} | MIT | https://github.com/facebook/react |
${npmRows.join('\n')}

The in-app login terminal uses node-pty (native addon, shipped unpacked next to the asar) and xterm.js (bundled into
the renderer). Auto-update uses electron-updater and the dependencies listed above.

### Brand

The Reelfold wordmark is drawn from outlines of the Inter typeface (Rasmus Andersson, https://github.com/rsms/inter),
SIL Open Font License 1.1 (https://openfontlicense.org). The launch-kit videos set their headlines in Inter too
(Latin subset in lib/vstudio/launch/fonts/, its OFL-1.1 licence alongside).

## Engine runtime (bundled)

| Component | Version | Licence | Source |
|---|---|---|---|
| CPython (python-build-standalone ${lock.python.release}) | ${lock.python.version} | PSF-2.0 (CPython); build scripts BSD-3-Clause; bundled OpenSSL Apache-2.0, SQLite public domain, libffi MIT, zlib Zlib, xz 0BSD, bzip2 bzip2-1.0.6, mpdecimal BSD-2-Clause, libedit/ncurses BSD/MIT | https://github.com/astral-sh/python-build-standalone |
| Reelfold engine (vstudio library + workflows) | same repository (monorepo root) | Reelfold Community License 1.0 | ${lock.vstudio.repo.replace(/\.git$/, '')} |

### FFmpeg (LGPL build)

The bundled \`ffmpeg\`/\`ffprobe\` are the conda-forge **LGPL** build of FFmpeg ${lock.ffmpeg.spec.split('=')[1]}
(configured \`--disable-gpl --enable-version3 --enable-shared\`, i.e. LGPL-3.0-or-later as a whole; no libx264/libx265).
FFmpeg and its libraries are dynamically linked shared libraries in \`resources/runtime/ffmpeg/\` and can be replaced
by the user. Corresponding source: FFmpeg ${lock.ffmpeg.spec.split('=')[1]} — ${lock.ffmpeg.source}; build recipe and
patches — ${lock.ffmpeg.recipe}; every library below — its conda-forge feedstock (recipe + upstream source URL and
checksum in \`recipe/meta.yaml\`). On request we will provide the exact sources for three years from distribution.
H.264 encoding uses the operating system (VideoToolbox / Media Foundation) or OpenH264 (BSD-2-Clause, built from
source; note that Cisco's patent licence covers only Cisco's own binaries).

Pillow's existing Raqm/HarfBuzz text layout also uses the same dynamically loaded FriBiDi (LGPL-2.1-or-later).
The macOS library's install ID is adjusted for Pillow's loader; no FriBiDi source is changed. The library stays
replaceable in the same runtime folder, with its licence and corresponding source listed below.

The shared paragraph renderer uses the same Pango/Cairo libraries; dictionary caption/card wrapping uses
the same ICU (MIT/Unicode licence). These dynamically linked libraries remain replaceable and their
original licences and component sources are listed below; no additional binding wheel is bundled.

Packages in the locked ffmpeg environments (only the libraries the media and text renderers load are shipped; the per-build list
is \`resources/runtime/licenses/ffmpeg-components.json\`):

| Package | Version | Licence | Targets | Source |
|---|---|---|---|---|
${ffRows.join('\n')}

Dual-licensed components are used under their non-GPL option: FreeType under the FreeType License (FTL), GMP under
LGPL-3.0-or-later, D-Bus under AFL-2.1. \`scripts/runtime/bundle.mjs\` warns if a GPL-only library ever enters the
ffmpeg closure and fails if libx264/libx265 appear.

### Python packages

Hash-locked in \`packaging/requirements/<target>.txt\`.

| Package | Version | Licence | Targets | Source |
|---|---|---|---|---|
${pyRows.join('\n')}

## Downloaded on first run (not in the installer)

Fetched from the upstream URLs pinned in \`packaging/assets.json\` into the app data folder and verified by sha256.

| Asset group | Targets | Licence | Host |
|---|---|---|---|
${assetRows.join('\n')}

Fonts: Noto Sans SC / Noto Serif SC (notofonts/noto-cjk), STIX Two Text and Instrument Serif (google/fonts), JetBrains
Mono, LXGW WenKai 霞鹜文楷 (lxgw/LxgwWenKai), Smiley Sans 得意黑 (atelier-anchor/smiley-sans) — all SIL Open
Font License 1.1 (https://openfontlicense.org). MediaPipe models (face landmarker, selfie segmenter, selfie multiclass
segmenter) — Apache-2.0, Google. Beat This! final0 checkpoint (beat / downbeat tracker, CPJKU / JKU Linz, read without
torch) — MIT. TransNet V2 weights (shot boundaries, Tomáš Souček, read without TensorFlow) — MIT. Whisper large-v3-turbo weights — MIT, OpenAI (MLX conversion: mlx-community;
CTranslate2 conversion: dropbox-dash / Mobius Labs). Kokoro-82M v1.0 weights and voices (the free offline voice, Apple
silicon; downloaded the first time a video needs it) — Apache-2.0, hexgrad (MLX conversion: mlx-community).
Qwen3-TTS-12Hz-1.7B-CustomVoice weights and speech tokenizer (the free Chinese voice, Apple silicon; an optional
download from Settings › Voice) — Apache-2.0, Alibaba Qwen team (8-bit MLX conversion: mlx-community); its text
tokenizer is read by the engine's own \`vstudio.qwen_bpe\` (Reelfold Community License), so transformers / tokenizers are not shipped.
RIFE 4.25 frame interpolation weights (smooth jump cuts and slow motion, Apple silicon) — MIT, hzwer / Practical-RIFE
(MLX conversion: mlx-community); the network code is the engine's own MLX port (\`vstudio.rife\`, Reelfold Community License).
chrome-headless-shell (Chrome for Testing build of Chromium, the headless browser for HTML covers / slides and
HyperFrames) — BSD-3-Clause and third-party licences, the full text in LICENSE.headless_shell inside the download.

The free voice's text front end (misaki, Apache-2.0) runs without its optional GPL / LGPL helpers: no espeak-ng
(espeakng-loader / phonemizer, GPL-3.0; English words missing from misaki's dictionaries are skipped instead) and no
num2words (LGPL-2.1; number words come from the engine's own \`vstudio.numwords_en\`, Reelfold Community License).

## Sample recording (in the installer)

\`packaging/sample/reelfold-sample.mp4\` ("Try with a sample"): made by the Reelfold project with no camera, people or
third-party media — voice synthesised with Kokoro-82M (Apache-2.0), slides drawn with Noto Sans SC (SIL OFL 1.1). The
recording itself is CC0 1.0 (\`packaging/sample/LICENSE.txt\`).

## Code adapted from other projects (in the engine)

The editing-program export (\`lib/vstudio/project/nle.py\`: Premiere / Resolve XML, 剪映 / CapCut drafts) is ported from
OpenFilm's \`nle.mjs\` / \`jianying.mjs\` and the look check (\`lib/vstudio/look.py\`) follows OpenFilm's \`look\` —
OpenFilm, MIT, Copyright (c) 2026 OpenFilm contributors, https://github.com/openfilm/openfilm. The notice is in
THIRD_PARTY_NOTICES.md at the repository root (in the app: resources/runtime/licenses/video-studio-THIRD_PARTY_NOTICES.md).

## Not bundled

The optional RVM matting engine used by the engine's cover workflow is GPL-3.0 and is never shipped with the app.
`;
fs.writeFileSync(path.join(ROOT, 'THIRD_PARTY_LICENSES.md'), md);
console.log(`THIRD_PARTY_LICENSES.md: ${pyRows.length} python packages, ${ffRows.length} ffmpeg packages, ${assetRows.length} asset groups`);
