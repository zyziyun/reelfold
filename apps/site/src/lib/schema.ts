// JSON-LD builders (schema.org). Visible text and structured data come from the same arrays.
import { SITE, site } from '../config';
import { FACTS } from './facts';
import { promo } from './promo';
import { tour } from './tour';
import { t, pathFor, HTML_LANG, type Lang } from '../i18n';

export const softwareApp = (lang: Lang) => ({
  '@context': 'https://schema.org',
  '@type': 'SoftwareApplication',
  name: lang === 'zh' ? SITE.nameZh : SITE.name,
  alternateName: [SITE.name, SITE.nameZh],
  applicationCategory: 'MultimediaApplication',
  applicationSubCategory: 'Video editor',
  operatingSystem: `macOS ${FACTS.minMacos} or later (Apple Silicon)${SITE.windowsDownloadUrl ? ', Windows (preview)' : ''}`,
  offers: { '@type': 'Offer', price: '0', priceCurrency: 'USD', availability: 'https://schema.org/InStock' },
  license: `${SITE.githubUrl}/blob/${SITE.version ? 'v' + SITE.version : 'main'}/LICENSE`,
  ...(SITE.downloadReady ? { downloadUrl: SITE.downloadUrl, installUrl: SITE.downloadUrl } : {}),
  ...(SITE.version ? { softwareVersion: SITE.version } : {}),
  image: `${site}/og/${lang}.png`,
  screenshot: `${site}/media/tour-031-jobs.jpg`,
  featureList: [tour[lang].review[0], ...t(lang).makes.items.map((x) => x.t)],
  author: { '@type': 'Organization', name: SITE.name, url: `${site}/` },
  url: `${site}${pathFor(lang)}`,
  sameAs: SITE.githubUrl,
  isAccessibleForFree: true,
  description: t(lang).meta.description,
  inLanguage: HTML_LANG[lang],
});

export const website = () => ({
  '@context': 'https://schema.org',
  '@type': 'WebSite',
  name: SITE.name,
  alternateName: SITE.nameZh,
  url: `${site}/`,
});

export const organization = () => ({
  '@context': 'https://schema.org',
  '@type': 'Organization',
  name: SITE.name,
  alternateName: SITE.nameZh,
  url: `${site}/`,
  logo: `${site}/icon-512.png`,
  sameAs: [SITE.githubUrl],
});

export const faqPage = (items: { q: string; a: string }[]) => ({
  '@context': 'https://schema.org',
  '@type': 'FAQPage',
  mainEntity: items.map((x) => ({ '@type': 'Question', name: x.q, acceptedAnswer: { '@type': 'Answer', text: x.a } })),
});

/** Home → page. `trail` = [[name, page id or null]]; entries without a page (section labels with no index page
 * of their own, such as "Use cases") are left out, because Google needs a URL for every item. */
export const breadcrumbs = (lang: Lang, trail: [string, string | null][]) => ({
  '@context': 'https://schema.org',
  '@type': 'BreadcrumbList',
  itemListElement: [[t(lang).page.home, ''] as [string, string | null], ...trail].filter(([, page]) => page !== null).map(([name, page], i) => ({
    '@type': 'ListItem',
    position: i + 1,
    name,
    item: `${site}${pathFor(lang, page!)}`,
  })),
});

/** Only emitted on a watch page with the matching visible, playable film. */
export const videoObject = (lang: Lang) => {
  const film = promo(lang);
  return {
    '@context': 'https://schema.org', '@type': 'VideoObject',
    name: film.title, description: film.description,
    thumbnailUrl: `${site}${film.poster}`, contentUrl: `${site}${film.src}`,
    uploadDate: film.uploadDate, duration: film.duration,
    inLanguage: film.mediaLang, url: `${site}${pathFor(lang, 'demo')}`,
    publisher: { '@type': 'Organization', name: SITE.name, url: `${site}/` },
  };
};
