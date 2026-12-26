import type { SourceEdit } from '../../../shared/sourceReview';

// Match the renderer's signed roll and overscan envelope without touching the source file.
export function levelPreview(edit: Partial<SourceEdit>, time: number, w: number, h: number) {
  const p = Math.min(1, Math.max(0, (time - edit.start!) / (edit.end! - edit.start!)));
  const ease = (x: number) => (1 - Math.cos(Math.PI * x)) / 2;
  const radians = (edit.value! * Math.PI) / 180;
  const ratio = Math.max(w / h, h / w);
  const pad = 1 + 6 / Math.min(w, h);
  let zoom = pad * (Math.cos(radians) + ratio * Math.abs(Math.sin(radians)));
  let angle = radians;
  if (edit.motion === 'spin' || edit.motion === 'spinBack') {
    const turn = ease(Math.max(0, (p - 0.3) / 0.7));
    angle = radians * ease(Math.min(1, p / 0.3)) + (edit.motion === 'spin' ? 2 : -2) * Math.PI * turn;
    const ramp = Math.min(1, 10 * Math.min(turn, 1 - turn));
    zoom += (pad * Math.hypot(1, ratio) - zoom) * (1 - (1 - ramp) ** 2);
  } else if (edit.motion !== 'straight') {
    angle *= ease(p);
    if (edit.motion === 'levelPulse') zoom += 0.14 * ease(2 * p);
  }
  return `scale(${zoom}) rotate(${angle}rad)`;
}
