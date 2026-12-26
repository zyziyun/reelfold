# Reelfold website (apps/site)

The [Reelfold website](https://reelfold.com/) introduces the desktop editor in English, Simplified Chinese, French and Spanish.
Astro builds the static pages. A Cloudflare Worker serves them together with the documentation.
Fonts are self-hosted. Ad measurement is off by default. See [Mac landing page](#mac-landing-page) for consent and configuration.
This workspace uses the [MIT license](LICENSE). The [desktop software](../../LICENSE) has separate terms.

## Pages (every page in 4 languages)

| Page | en | 中文 | Français | Español |
|---|---|---|---|---|
| Home | `/` | `/zh/` | `/fr/` | `/es/` |
| App demo | `/demo/` | `/zh/demo/` | `/fr/demo/` | `/es/demo/` |
| Downloads | `/download/` | `/zh/download/` | `/fr/download/` | `/es/download/` |
| Mac editor | `/mac-video-editor/` | `/zh/mac-video-editor/` | `/fr/mac-video-editor/` | `/es/mac-video-editor/` |
| Changelog | `/changelog/` | `/zh/changelog/` | `/fr/changelog/` | `/es/changelog/` |
| Use cases | `/podcast-clips/`, `/interview-clips/`, `/course-slicing/`, `/course-from-notes/`, `/travel-vlog/`, `/talking-head/`, `/studios/` | `/zh/…` | `/fr/…` | `/es/…` |
| Platform specs | `/platforms/` (anchor per platform, e.g. `/platforms/#xiaohongshu`) | `/zh/platforms/` | … | … |
| Comparisons | `/compare/opus-clip/`, `/compare/descript/`, `/compare/capcut/` | `/zh/compare/…` | … | … |
| Legal drafts (noindex) | `/privacy/`, `/terms/` | 中文 | English text + note | English text + note |

`/docs/` (nav + footer) is the separate Starlight docs site (`apps/docs`), copied into `dist/docs` at deploy time;
this site never builds anything under `/docs`. Old `/en/*` URLs are static redirect pages.

## Run

```bash
npm install
npm run dev          # http://localhost:4321
npm run build        # static site in dist/ (+ sitemap-index.xml)
npm run check        # copy rules + site checks on dist/ (below)
npm run preview      # serve dist/
npm run screenshots  # node scripts/screenshot.mjs <baseUrl> [name-regex]: full-page PNGs into screenshots/
npm run deploy       # manual build + wrangler deploy (see ../../docs/CI_CD.md for production deployments)
```

Generators (outputs are committed, so `npm run build` needs only Node):

| Command | Writes | When |
|---|---|---|
| `npm run fonts:zh` | `public/fonts/noto-serif-sc-600-{core,extra}.woff2`, `src/styles/zh-font.css`, `src/data/zh-font.json` | after changing 中文 headings (build first). Needs `pip install fonttools brotli` |
| `npm run og` | `public/og/{en,zh,fr,es}.png` (1200×630) | after changing the hero copy. Needs Playwright + Chrome, ImageMagick |
| `npm run platforms` | `src/data/platforms.json` from `lib/vstudio/platform.py` | after the engine's platform profiles change |
| `python3 scripts/fr-typo.py` | narrow no-break spaces in French strings (before `: ; ? !` and inside `« »`) | after editing French copy |
| `node scripts/brand.mjs` | favicons, app icons, `site.webmanifest` | after a logo change |

## Structure

```
src/config.ts               URL, GitHub / download URLs, docs paths, skill command, and `downloadReady` (below)
src/i18n/{en,zh,fr,es}.ts   home + shared UI copy; zh/fr/es are typed against en (a missing key fails the build)
src/i18n/index.ts           LANGS, HTML_LANG, HREFLANG (en, zh-Hans, fr, es), prefix(), pathFor()
src/content/usecases.ts     the 7 use-case pages, written per language
src/content/compare.ts      the 3 comparison pages: values, notes, sources, CHECKED date
src/content/platforms.ts    /platforms/ copy; numbers come from src/data/platforms.json
src/data/batch.ts           lecture examples, timecodes and quality checks by locale
src/layouts/Base.astro      <html lang>, head (Seo), fonts preload, nav, footer, the inline script
src/components/             Seo, SiteNav, SiteFooter, Ctas, Print, Img (AVIF+WebP <picture>), Faq, Crumbs, Related,
                            Icon, Logo, home/* (Hero, Tour, Gallery, Proof, Steps, Makes, Audiences, Batch, Platforms, ThreeUp,
                            NextTeaser, OpenSource, FinalCta), Privacy, Terms
src/views/                  page templates (HomePage, UseCasePage, ComparePage, PlatformsPage, LegalPage)
src/pages/                  thin route files: / , /[slug]/, /compare/[tool]/, /platforms/, … and the same under zh/ fr/ es/
src/lib/                    zhHeading (中文 clause-safe line breaks), images (screenshot registry), schema (JSON-LD),
                            releaseStatus (build-time downloadReady from the GitHub API)
src/assets/                 app screenshots (re-rendered with the Reelfold name), batch covers, demo sheets
src/styles/global.css       tokens + all component styles (ported from the F prototype)
scripts/                    check-copy, check-site, subset-zh-font.py, og, export-platforms.py, fr-typo.py, screenshot, brand
docs/SEO_SUBMIT.md          Google Search Console, Bing Webmaster, 百度站长 steps
```

## Recordings and screenshots

- **Home tour** at `/#tour` starts with footage review, followed by parallel projects, phone review and export formats.
  Keep `src/lib/tour.ts` chapter times and labels aligned with the `tour-*` video and poster pairs in `public/media/`.
- **30-second demo** at `/demo/` uses `reelfold-demo-{en,zh}.mp4`, matching posters and four WebVTT tracks.
  Update `src/lib/promo.ts`, the media manifest and the video sitemap together when changing a film.
- **App screenshots** (`src/assets/app/*-{en,zh}.webp`, `src/lib/images.ts`): 2880×1800 (1440×900 at 2x), light
  theme, from a desk build of `main` on an isolated temp profile (own userData / VSTUDIO_HOME / cache), with real engine
  runs and Claude Code as the AI. Footage is CC0 / public domain only (see "Image credits"); never a creator's own
  footage, names or paths. `HOME_DASH` is the Home dashboard shot. Output sheets (`src/assets/demos/`) are frames of
  the clips those runs exported.

## Image credits

All footage in the screenshots and sheets is from Wikimedia Commons under CC0 (public domain dedication); no credit is
required, it is listed here as a courtesy:

- Talk: "The Research Stadium" (Daniel Mietchen) · classroom talk: "Interview with a Teacher - Glen Caruso"
  (Chase Bohannon, Glen Caruso)
- Australian coast: "Aerial view of sea and boats" (Wayne McKelvie), "Forster breakwater and beach", "Panoramic view of
  Stockton Beach", "Black Head Beach, New South Wales", "Southern Wallabi Beach surf conditions…", "Surf Life Saving NSW
  drone operation at a beach" (JaredMcKenzie), "Sunrise Glow Over Surf Beach…", "Federation Hut near Mt Feathertop"
  (Bracteantha)
- River surfing: "Die Ewige Welle und Surfers in Augsburg" (Sillerkiil)
- Okanagan: "After Sunset on the Sandbar at the Mouth of Mission Creek", "Autumn Cattails at Sunset in East Kelowna",
  "Aerial View of Crags of Kelowna Mountain in Early Winter", "Dying Light on Okanagan Mountain", "Glimpses of Lake
  Okanagan from the Fairlane trail…", "Forward View of CCGS McIntyre Bay" (Extemporalist)

Course episodes are rendered by the engine from lesson notes written for the demo (diagrams + offline Kokoro voice).

## Downloads and deployments

At build time, `src/lib/releaseStatus.ts` checks [the latest GitHub release](https://github.com/zyziyun/reelfold/releases/latest)
for a Mac DMG and an optional Windows x64 preview installer. Mac buttons lead to GitHub Releases.
For local previews, `SITE_DOWNLOAD_READY=1` or `0` overrides Mac availability.

Pull requests and pushes to main run build checks. The [web workflow](../../.github/workflows/deploy-web.yml)
deploys production from main on a published app release or a manual dispatch from main.

## SEO

- Per page and language: `<title>`, description, self canonical, hreflang `en` / `zh-Hans` / `fr` / `es` / `x-default`,
  `og:*` (locale + alternates, 1200×630 image per language), Twitter card.
- Titles ≤ 70 characters (中文 ≤ 40), descriptions ≤ 160 (中文 ≤ 100), checked by `npm run check`.
- JSON-LD: home = SoftwareApplication (price 0, version-specific license, operating systems, version, download URL once released, screenshot,
  features) + Organization + FAQPage; use-case, compare and platform
  pages = BreadcrumbList + FAQPage. FAQ JSON-LD is built from the same arrays as the visible `<details>`.
- `sitemap-index.xml` (`@astrojs/sitemap`, every indexable URL with `xhtml:link` alternates); `robots.txt` points to it.
  Legal drafts are `noindex` and not in the sitemap.
- `npm run check` (scripts/check-site.mjs) fails on: not exactly one h1, skipped heading levels, missing
  title/description, non-absolute or wrong canonical, incomplete or non-reciprocal hreflang, JSON-LD that does not
  parse, missing OG image, `<img>` without alt/width/height, broken internal links or `#anchors`, third-party
  resources, and 中文 heading characters missing from the font subset.

## Copy rules

Enforced by `npm run check:copy` on the built HTML: no em-dashes; no hype words (最, 第一, 100%, 首个, 唯一, 顶级, 极致,
颠覆, 爆款, 保证; best, ultimate, guaranteed, 10x, seamless …). Keep each batch example tied to its source, locale and measured results.
Check comparison facts against dated primary sources. See the image credits above for the sample footage.

## Lighthouse (local builds)

Mobile and desktop for `/`, `/zh/`, `/fr/`, `/es/`: Performance 98–100, Accessibility 100, Best Practices 100, SEO 100
(mobile LCP 2.2–2.3 s, CLS 0, TBT 0). `/podcast-clips/`, `/compare/descript/`, `/zh/platforms/` mobile: 99–100 / 100 / 100 / 100.

2026-10-12, local build served without compression (`python3 -m http.server`), Lighthouse 12, simulated throttling:
mobile `/` 89 → 90, `/zh/` 82 → 87, `/podcast-clips/` 93 → 97, `/zh/course-slicing/` 83 → 93, `/fr/` 89 → 90;
desktop 99–100 → 100 everywhere; Accessibility, Best Practices and SEO 100 before and after.

## Before publishing

Verify download links, tour playback, language switching and the [site and docs build](../../docs/CI_CD.md).
Check the sources in `src/content/compare.ts` before updating comparison dates.
See [Search engine setup](docs/SEO_SUBMIT.md) for indexing steps.

## Mac landing page

Use `/mac-video-editor/` or the same path under `/zh/`, `/fr/` or `/es/`.
Optional public build settings (GitHub Actions repository variables) are
`GOOGLE_ADS_SEND_TO` (the full Google Ads conversion destination, AW-ID/label)
and `OPENAI_PIXEL_ID` (the web pixel ID, never a secret key). Leave both empty
to omit measurement. Redeploy after changing them.

Only this page offers measurement, only for the matching provider and only after
opt-in. Use auto-tagging (gclid, gbraid, wbraid or oppref) or utm_source=google
or chatgpt with utm_medium=cpc. Keep personal information out of campaign URLs.
Disable automatic advanced matching in the provider dashboards. The Google Ads
conversion and OpenAI custom event `github_download_click` mean the first click
through to Mac releases on that page, not a transfer or an install. Configure the
corresponding click goal in each provider dashboard. No email, copy or repository
star action counts. Declining or blocking scripts leaves download links functional.
