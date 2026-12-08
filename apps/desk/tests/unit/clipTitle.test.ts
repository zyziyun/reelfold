// The editor's and the studio clip page's heading: what the engine names for itself ("main", "primary.final",
// "vlog-1") reads as the kind of video, a name she gave is shown as it is, and the plain heading is never saved as a name.
import { afterEach, describe, expect, it } from 'vitest';
import { setLang } from '../../src/renderer/src/i18n';
import { isNewName, titleLabel } from '../../src/renderer/src/v4/ClipTitle';

afterEach(() => setLang('en'));

describe('clip heading', () => {
  const th = { name: 'talkinghead-1', type: 'talkinghead' };
  it('an engine name reads as the kind of video', () => {
    expect(titleLabel('main', th)).not.toMatch(/main|talkinghead/);
    expect(titleLabel('primary.final', { name: 'vlog-1', type: 'vlog' })).not.toMatch(/primary|vlog-1/);
    expect(titleLabel('main', th)).toBe(titleLabel('primary.final', th));
  });
  it('the second of several videos is numbered', () => {
    expect(titleLabel('main', th, [2, 3])).toMatch(/2/);
  });
  it('her own name is kept', () => {
    expect(titleLabel('Why I left my job', th)).toBe('Why I left my job');
    expect(titleLabel('Recording Dec 8, 05:29 AM', null)).toBe('Recording Dec 8, 05:29 AM');
  });
  it('leaving the plain heading as it was renames nothing', () => {
    const label = titleLabel('main', th);
    expect(isNewName(label, 'main', label)).toBe(false);
    expect(isNewName('main', 'main', label)).toBe(false);
    expect(isNewName('My take', 'main', label)).toBe(true);
  });
});
