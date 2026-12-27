// Poster extraction is transient. A mounted tile must not reserve a decoder
// until it is visible or keep one after its still is ready.
export class PosterQueue {
  private active = 0;
  private waiting = new Set<() => void>();

  constructor(private slots: number) {}

  request(start: () => void) {
    let running = false;
    const enter = () => {
      running = true;
      this.active++;
      start();
    };
    if (this.active < this.slots) enter();
    else this.waiting.add(enter);
    return () => {
      if (!running) {
        this.waiting.delete(enter);
        return;
      }
      running = false;
      this.active--;
      const next = this.waiting.values().next().value;
      if (next) {
        this.waiting.delete(next);
        next();
      }
    };
  }
}
