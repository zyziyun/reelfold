// /llms.txt (https://llmstxt.org): a plain-text map of the site and docs for AI assistants. Generated at build time
// from the same content as the pages (use cases, comparisons, docs paths), so it never drifts.
import type { APIRoute } from 'astro';
import { SITE, site, SKILL_CMD } from '../config';
import { en } from '../i18n/en';
import { USE_CASES, useCase } from '../content/usecases';
import { COMPARE, compare } from '../content/compare';
import { FACTS } from '../lib/facts';

const docs = (p: string) => `${site}/docs/${p}`;
const lines = [
  `# ${SITE.name}`,
  '',
  `> ${SITE.name} (${SITE.nameZh}) is a free video workbench for creators and course makers. It edits your own footage into a batch of videos for ${FACTS.platforms} platforms, in English and Chinese, on your Mac, and helps you publish. The same engine installs as a Claude Code skill (video-studio).`,
  '',
  `- Mac app: Apple Silicon, macOS ${FACTS.minMacos} or later. Windows is a preview. A Mac App Store edition (Reelfold Lite) is coming.`,
  '- AI: your own Claude Code or Codex subscription, an API key, or a local model. Editing, captions and rendering run locally; there are no render credits.',
  `- Current source: ${en.os.l} ${SITE.githubUrl}/blob/main/LICENSE. Earlier MIT grants remain valid.`,
  `- Source: ${SITE.githubUrl}`,
  '',
  '## Get started',
  `- [AI video editor for Mac](${site}/mac-video-editor/): highlights, captions and local rendering`,
  ...(SITE.downloadReady ? [`- [Latest stable Mac download](${SITE.downloadUrl}): choose the DMG under Assets${SITE.version ? ' (v' + SITE.version + ')' : ''}`] : []),
  `- [Download](${site}/download/): DMG, Windows preview, Claude Code skill, editions compared`,
  `- [What is Reelfold](${docs('start/what-is-reelfold/')})`,
  `- [Install the Mac app](${docs('start/install-mac/')})`,
  `- [Install the Claude Code skill](${docs('start/install-skill/')}): \`${SKILL_CMD.join(' && ')}\``,
  `- [Your first project](${docs('start/first-project/')})`,
  `- [Editions: Mac, App Store, Windows](${docs('help/editions/')})`,
  `- [Docs index](${docs('')})`,
  '',
  '## Use cases',
  `- [Review footage](${site}/#tour): add time-stamped notes to individual clips, attach photos and export each edit separately.`,
  ...USE_CASES.map((s) => `- [${useCase(s, 'en').nav}](${site}/${s}/): ${useCase(s, 'en').description}`),
  '',
  '## Guides',
  ...[
    ['Review footage one clip at a time', 'app/review-footage/'],
    ['Talking-head videos', 'guides/talking-head/'],
    ['Long video to clips', 'guides/long-video-to-clips/'],
    ['Podcast clips', 'guides/podcast-clips/'],
    ['Course slicing', 'guides/course-slicing/'],
    ['Vlogs', 'guides/vlog/'],
    ['Photo stories', 'guides/photo-story/'],
    ['Promo recut', 'guides/promo-recut/'],
    ['Product videos', 'guides/product-video/'],
    ['Company films', 'guides/company-film/'],
    ['Creator workspace for learning and commentary', 'guides/learning-commentary/'],
    ['Record yourself', 'guides/recording/'],
    ['Bilingual subtitles', 'guides/bilingual-subtitles/'],
    ['Scheduling and publishing', 'guides/scheduling-publishing/'],
  ].map(([t, p]) => `- [${t}](${docs(p)})`),
  '',
  '## Compare',
  ...COMPARE.map((s) => `- [Reelfold vs ${compare(s, 'en').name}](${site}/compare/${s}/)`),
  '',
  '## Optional',
  `- [Platform specs](${site}/platforms/): aspect ratio, length, cover size and copy limits for each platform`,
  `- [Changelog](${site}/changelog/)`,
  `- [Demo video](${site}/demo/)`,
  `- [Privacy](${site}/privacy/)`,
  `- [FAQ](${site}/#faq): ${en.faq.items.length} questions`,
  '',
];

export const GET: APIRoute = () => new Response(lines.join('\n'), { headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
