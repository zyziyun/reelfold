// Reelfold brand mark for the app chrome (sidebar header, first open). Brand D1 (docs/brand/symbol-on-*.svg,
// wordmark-on-*.svg): three vertical clip cards fanned from one point, the front one teal. Inline SVG so it follows the
// theme through CSS variables (--brand-sun: the front card, --brand-cut: the cards behind it; the wordmark is
// currentColor) and needs no asset loader.
import { useId } from 'react';

const CARD = 'M447,300 H577 A40,40 0 0 1 617,340 V633 A40,40 0 0 1 577,673 H447 A40,40 0 0 1 407,633 V340 A40,40 0 0 1 447,300 Z';
/** the fan, back to front: each card is cut out where the cards in front of it (stroked 52 units) overlap it */
const ANGLES = [-22, 0, 22];
const rot = (a: number) => `rotate(${a} 512 900)`;

/** Three vertical clip cards fanned out from one point; the front one (teal) is the clip that is ready. */
export function BrandSymbol({ size = 22 }: { size?: number }) {
  const id = useId().replace(/:/g, '');
  return (
    <svg className="brand-symbol" width={size} height={(size * 359) / 512} viewBox="0 0 512 359" aria-hidden="true">
      <g transform="scale(0.70959) translate(-151.23 -261.35)">
        <defs>
          {ANGLES.slice(0, -1).map((_, i) => (
            <mask key={i} id={`${id}m${i}`} maskUnits="userSpaceOnUse" x="-200" y="-200" width="1424" height="1424">
              <rect x="-200" y="-200" width="1424" height="1424" fill="#fff" />
              {ANGLES.slice(i + 1).map((a) => (
                <path key={a} d={CARD} transform={rot(a)} fill="#000" stroke="#000" strokeWidth={52} strokeLinejoin="round" />
              ))}
            </mask>
          ))}
        </defs>
        {ANGLES.map((a, i) =>
          i === ANGLES.length - 1 ? (
            <path key={a} d={CARD} transform={rot(a)} fill="var(--brand-sun)" />
          ) : (
            <g key={a} mask={`url(#${id}m${i})`}>
              <path d={CARD} transform={rot(a)} fill="var(--brand-cut)" />
            </g>
          ),
        )}
      </g>
    </svg>
  );
}

const WORD = 'M359.4 204V94.9H384.3V113.1H385.4Q388.4 103.6 395.7 98.5Q403 93.3 412.4 93.3Q414.5 93.3 417.2 93.5Q419.8 93.7 421.6 94.1V117.7Q420 117.2 416.4 116.7Q412.9 116.2 409.7 116.2Q402.6 116.2 397.1 119.2Q391.5 122.3 388.3 127.6Q385.1 132.9 385.1 139.9V204ZM478.5 206.2Q462.1 206.2 450.2 199.3Q438.3 192.4 431.9 179.8Q425.5 167.2 425.5 150.1Q425.5 133.3 431.9 120.5Q438.3 107.8 449.9 100.6Q461.5 93.5 477.1 93.5Q487.2 93.5 496.2 96.7Q505.2 100 512.1 106.7Q519 113.4 523 123.8Q527 134.2 527 148.6V156.5H437.5V139.2H502.3Q502.3 131.8 499.2 126Q496 120.2 490.5 116.9Q484.9 113.5 477.5 113.5Q469.6 113.5 463.6 117.3Q457.7 121.1 454.4 127.2Q451.1 133.4 451 140.7V155.8Q451 165.3 454.5 172.1Q457.9 178.9 464.2 182.5Q470.4 186.1 478.8 186.1Q484.4 186.1 489 184.5Q493.6 182.9 496.9 179.8Q500.2 176.6 501.9 172L525.9 174.7Q523.7 184.2 517.3 191.3Q510.9 198.4 501.1 202.3Q491.2 206.2 478.5 206.2ZM593 206.2Q576.6 206.2 564.7 199.3Q552.8 192.4 546.4 179.8Q540 167.2 540 150.1Q540 133.3 546.4 120.5Q552.9 107.8 564.5 100.6Q576.1 93.5 591.7 93.5Q601.7 93.5 610.7 96.7Q619.7 100 626.6 106.7Q633.6 113.4 637.5 123.8Q641.5 134.2 641.5 148.6V156.5H552.1V139.2H616.8Q616.8 131.8 613.7 126Q610.6 120.2 605 116.9Q599.4 113.5 592 113.5Q584.1 113.5 578.1 117.3Q572.2 121.1 568.9 127.2Q565.6 133.4 565.5 140.7V155.8Q565.5 165.3 569 172.1Q572.5 178.9 578.7 182.5Q585 186.1 593.4 186.1Q599 186.1 603.5 184.5Q608.1 182.9 611.4 179.8Q614.7 176.6 616.4 172L640.5 174.7Q638.2 184.2 631.8 191.3Q625.5 198.4 615.6 202.3Q605.7 206.2 593 206.2ZM685 58.5V204H659.2V58.5ZM762.6 94.9V114.8H698.2V94.9ZM714.3 204V84.6Q714.3 73.6 718.9 66.3Q723.4 59 731.2 55.4Q738.9 51.7 748.4 51.7Q755.1 51.7 760.2 52.8Q765.4 53.8 767.9 54.7L762.8 74.6Q761.1 74.1 758.7 73.6Q756.2 73 753.2 73Q745.9 73 743 76.5Q740 79.9 740 86.3V204ZM822.3 206.2Q806.3 206.2 794.6 199.1Q782.9 192.1 776.4 179.4Q770 166.8 770 149.9Q770 133 776.4 120.3Q782.9 107.6 794.6 100.5Q806.3 93.5 822.3 93.5Q838.2 93.5 850 100.5Q861.7 107.6 868.1 120.3Q874.5 133 874.5 149.9Q874.5 166.8 868.1 179.4Q861.7 192.1 850 199.1Q838.2 206.2 822.3 206.2ZM822.4 185.5Q831.1 185.5 836.9 180.7Q842.7 176 845.6 167.9Q848.5 159.8 848.5 149.8Q848.5 139.8 845.6 131.7Q842.7 123.5 836.9 118.7Q831.1 113.9 822.4 113.9Q813.6 113.9 807.7 118.7Q801.8 123.5 799 131.7Q796.1 139.8 796.1 149.8Q796.1 159.8 799 167.9Q801.8 176 807.7 180.7Q813.6 185.5 822.4 185.5ZM918 58.5V204H892.3V58.5ZM980.9 205.9Q968.1 205.9 957.9 199.3Q947.7 192.7 941.8 180.2Q936 167.6 936 149.6Q936 131.4 941.9 118.9Q947.9 106.4 958.2 99.9Q968.4 93.5 981 93.5Q990.6 93.5 996.8 96.7Q1002.9 100 1006.6 104.5Q1010.2 109 1012.1 112.9H1013.2V58.5H1039V204H1013.7V186.8H1012.1Q1010.1 190.8 1006.4 195.2Q1002.7 199.7 996.5 202.8Q990.3 205.9 980.9 205.9ZM988.1 184.9Q996.3 184.9 1002 180.4Q1007.7 176 1010.7 168Q1013.7 160.1 1013.7 149.5Q1013.7 138.9 1010.8 131.1Q1007.8 123.2 1002.1 118.9Q996.3 114.6 988.1 114.6Q979.5 114.6 973.7 119.1Q968 123.6 965.1 131.4Q962.1 139.3 962.1 149.5Q962.1 159.7 965.1 167.7Q968.1 175.7 973.8 180.3Q979.6 184.9 988.1 184.9Z';

/** "reelfold" (lowercase wordmark, outlined, D1); colour = currentColor. */
export function BrandWordmark({ height = 22 }: { height?: number }) {
  return (
    <svg className="brand-word" height={height} width={(height * 680) / 155} viewBox="359 51.5 680 155" aria-hidden="true">
      <path d={WORD} fill="currentColor" />
    </svg>
  );
}
