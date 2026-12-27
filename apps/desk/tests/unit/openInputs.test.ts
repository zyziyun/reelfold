import { describe, expect, it, vi } from 'vitest';
import { openInputs } from '../../src/renderer/src/create/record/openInputs';

describe('recorder input recovery', () => {
  const preferred = { cam: 'usb-video', mic: 'usb-audio' };
  const yes = () => true;
  for (const [video, audio] of [[true, true], [false, true], [true, false], [false, false]]) {
    it('keeps available inputs: camera ' + video + ', mic ' + audio, async () => {
      const ask = vi.fn(async (cam: string | null, mic: string | null) => {
        if (cam && !video) throw new DOMException('unplugged', 'OverconstrainedError');
        if (mic && !audio) throw new DOMException('unplugged', 'NotFoundError');
        return {} as MediaStream;
      });
      await openInputs(preferred, ask, yes);
      expect(ask).toHaveBeenLastCalledWith(video ? preferred.cam : null, audio ? preferred.mic : null);
      if (video && audio) expect(ask).toHaveBeenCalledOnce();
    });
  }
  it('does not silently retry permission or hardware errors', async () => {
    for (const name of ['NotAllowedError', 'NotReadableError']) {
      const ask = vi.fn().mockRejectedValue(new DOMException('blocked', name));
      await expect(openInputs(preferred, ask, yes)).rejects.toMatchObject({ name });
      expect(ask).toHaveBeenCalledOnce();
    }
  });
  it('stops trying when the preview closes and propagates the final missing-device error', async () => {
    const ask = vi.fn().mockRejectedValue(new DOMException('missing', 'NotFoundError'));
    expect(await openInputs(preferred, ask, () => !ask.mock.calls.length)).toBeNull();
    expect(ask).toHaveBeenCalledOnce();
    await expect(openInputs({}, ask, yes)).rejects.toMatchObject({ name: 'NotFoundError' });
  });
});
