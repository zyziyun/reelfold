// Finished-video gallery under the hero (components/home/Gallery.astro). OFF until the owner approves real outputs.
//
// Rules for every clip (none of these may be skipped):
//   - only outputs the owner has approved for public use, in writing, one by one
//   - never footage from the owner's private folders (test-videos/, workspace/) without that approval, and never a
//     third party's face or voice without their consent
//   - 9:16 H.264 loop, 6 to 10 s, muted, at most 1.5 MB, plus an AVIF/JPG poster; stored in public/media/gallery/
//     with a scoped .gitignore exception (like the demo MP4s); check-site.mjs then verifies every src and poster
//   - `request` is the sentence that really made it; `minutes` and `cost` are measured on that run, or left out
//
// TODO (owner): pick and approve the clips. Candidate outputs, one per category, international-first order:
//   [ ] Talking head  : a zh or en 口播 short with the notes panel and chapter bar (the talking-head workflow)
//   [ ] Vlog          : a calm or cine vlog from DJI or phone footage (the vlog workflow, cine style)
//   [ ] Promo         : a promo recut with split screen and screenshot cards (promo-recut)
//   [ ] Company film  : only after a company render passes its own review (audits so far: not accepted)
//   [ ] Product       : only after a product render passes its own review (audits so far: not accepted)
//   [ ] Photo story   : a narrated photo story with face cards or stamps (photo-story)
//   [ ] Course clip   : a lecture slice with readable code or slides (longform-to-short / lesson-clips)
// Then: add the entries below, set GALLERY_ON = true, build, and run `npm run check`.
import type { Lang } from '../i18n';

export const GALLERY_ON = false;

export type GalleryTab = 'talking' | 'vlog' | 'promo' | 'company' | 'product' | 'photo' | 'course';
/** Tab order: international-first, the creator's own footage first. */
export const GALLERY_TABS: GalleryTab[] = ['talking', 'vlog', 'promo', 'company', 'product', 'photo', 'course'];

export interface GalleryItem {
  tab: GalleryTab;
  /** /media/gallery/<file>.mp4 and its poster, both under public/ */
  src: string;
  poster: string;
  /** the request that made it, per language (English is the fallback) */
  request: Partial<Record<Lang, string>> & { en: string };
  /** measured on that run; omit when not measured */
  minutes?: number;
  cost?: string;
  width: number;
  height: number;
}

export const GALLERY: GalleryItem[] = [];

export const galleryVisible = () => GALLERY_ON && GALLERY.length > 0;
