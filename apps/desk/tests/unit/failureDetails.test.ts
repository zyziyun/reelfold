import { afterEach, describe, expect, it } from 'vitest';
import type { PilotFailure } from '../../src/shared/v02';
import { setLang } from '../../src/renderer/src/i18n';
import { failureDetails, failureReason, NO_RETRY } from '../../src/renderer/src/v4/Failure';

const promo: PilotFailure = { state: 'failed', code: 'stage', provider: null, stage: 'render', at: 1,
  error: 'render: RuntimeError: launch_kit.py exit 1: launch-kit render failed: TypeError: sequence item 5: expected str instance, NoneType found' };
afterEach(() => setLang('en'));
describe('failed render diagnostics', () => {
  it('keeps the cause that the generic stage reason cannot explain', () => {
    expect(failureReason(promo)).toContain('Render');
    expect(failureDetails(promo)).toContain('TypeError: sequence item 5: expected str instance, NoneType found');
  });
  it('copyable diagnostics hide credentials and private paths', () => {
    const privatePath = ['', 'Users', 'example', 'Customers', 'private', 'project.mp4'].join('/');
    const detail = failureDetails({ ...promo, error: `${promo.error}\n${privatePath}\ntoken=super-secret-value\nme@example.com` });
    expect(detail).toContain('TypeError:');
    for (const secret of ['example/Customers', 'private/project', 'super-secret-value', 'me@example.com']) expect(detail).not.toContain(secret);
  });
  it('does not produce details without an error and bounds long logs', () => {
    expect(failureDetails({ ...promo, error: '  ' })).toBe('');
    expect(failureDetails({ ...promo, error: 'Error\n'.repeat(1000) }).length).toBeLessThanOrEqual(4001);
  });
});

describe('a recording with no speech', () => {
  const silent: PilotFailure = { state: 'failed', code: 'stage-no-speech', provider: null, stage: 'cleanup', at: 1,
    params: { fix: 'check-mic' }, error: 'cleanup: NoSpeechError: no speech was heard in this recording (a1.json: no sentences)' };
  it('says what happened and what to do, never the raw error', () => {
    const r = failureReason(silent);
    expect(r).toBe('No speech was heard in this recording. Check that the right microphone is picked and not muted, then record again.');
    expect(r).not.toContain('Error');
    expect(failureDetails(silent)).toContain('no sentences'); // the raw detail stays behind the disclosure
  });
  it('offers no Try again', () => {
    expect(NO_RETRY.has(silent.code)).toBe(true);
    expect(NO_RETRY.has('stage')).toBe(false);
  });
  it('has its words in every language', () => {
    for (const l of ['zh-CN', 'fr'] as const) {
      setLang(l);
      expect(failureReason(silent)).not.toMatch(/fail\.|⟦/);
    }
  });
});

