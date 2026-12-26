// Shared by the visible player, watch pages and video sitemap.
import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { HREFLANG, LANG_NAME, type Lang } from '../i18n';
import { tour } from './tour';
const demoCopy = {
  en: { title: 'Reelfold demo | Parallel editing, mobile review and export', description: 'Follow two edits at once, review a cut on your phone and compare three formats before export.', heading: 'See Reelfold in 30 seconds.', link: 'Watch the app demo', language: 'English titles · Silent', guide: 'Try the workflow', next: 'Make several videos from a folder' },
  zh: { title: '千剪 Reelfold 演示｜并行剪辑、手机审片与多平台导出', description: '同时跟进两组剪辑任务，在手机上确认剪辑建议，导出前对比三种画幅。', heading: '30 秒了解千剪', link: '观看应用演示', language: '中文画面说明 · 无声', guide: '试试这个流程', next: '从文件夹做一组视频' },
  fr: { title: 'Démo Reelfold | Montage en parallèle, révision et export', description: 'Suivez deux montages à la fois, validez une coupe sur votre téléphone et comparez trois formats avant l’export.', heading: 'Reelfold en 30 secondes.', link: 'Voir la démo', language: 'Interface en anglais · Sous-titres français · Sans son', guide: 'Essayer le workflow', next: 'Créer plusieurs vidéos depuis un dossier' },
  es: { title: 'Demo de Reelfold | Edición en paralelo, revisión y exportación', description: 'Sigue dos proyectos a la vez, revisa un corte desde el móvil y compara tres formatos antes de exportar.', heading: 'Reelfold en 30 segundos.', link: 'Ver la demo', language: 'Interfaz en inglés · Subtítulos en español · Sin sonido', guide: 'Probar el flujo', next: 'Crear varios vídeos desde una carpeta' },
} as const;
export function promo(lang: Lang) {
  const mediaLang = lang === 'zh' ? 'zh' : 'en';
  const src = `/media/reelfold-demo-${mediaLang}.mp4`;
  const poster = `/media/reelfold-demo-${mediaLang}.jpg`;
  // WebVTT of the on-screen titles; the player shows it as a captions track
  const captions = `/media/reelfold-demo-${lang}.vtt`;
  const hasCaptions = existsSync(join(process.cwd(), 'public', captions));
  const available = [src, poster].every(p => existsSync(join(process.cwd(), 'public', p)));
  return { src, poster, captionLang: HREFLANG[lang], captionLabel: LANG_NAME[lang], translated: mediaLang !== lang, captions: hasCaptions ? captions : null, available, mediaLang, duration: 'PT30S', uploadDate: '2026-12-20', note: tour[lang].note, steps: tour[lang].scenes.map(scene => scene[1]), ...demoCopy[lang] };
}
