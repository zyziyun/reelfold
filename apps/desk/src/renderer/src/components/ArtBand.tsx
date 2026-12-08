// The background image as a soft band: a fixed-size box (no layout shift), the image lazy-loaded behind a scrim
// from the Sand background that fades into the page, so text over it keeps AA contrast in both themes.
import { useArt } from '../lib/art';

export function ArtBand({ className = '', testId = 'art-band' }: { className?: string; testId?: string }) {
  const art = useArt();
  if (!art) return null;
  return (
    <div className={`art-band ${className}`} aria-hidden="true" data-testid={testId} data-art={art.id}>
      <img src={art.url} alt="" loading="lazy" decoding="async" style={{ objectPosition: art.pos }} />
    </div>
  );
}
