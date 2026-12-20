import { expect, it } from 'vitest';
import { exportStatus, type ExportRun } from '../../src/renderer/src/v4/chat/exportStatus';

const row = { stage: 'final', progress: 1, done: true, file: 'out.mp4' };
const run: ExportRun = { state: 'done', started: 1, job: 'job', targets: ['primary'], rows: { primary: row } };

it('counts a project export only after rendering finishes with a file', () => {
  expect(exportStatus(run).complete).toBe(true);
  for (const state of ['running', 'failed', 'stopped'] as const)
    expect(exportStatus({ ...run, state }).complete).toBe(false);
  expect(exportStatus({ ...run, rows: {} }).complete).toBe(false);
});

it('waits for every destination copy and keeps failures visible', () => {
  const multi = { ...run, dir: '/chosen', targets: ['primary', 'other'] };
  const check = (other: ExportRun['rows'][string]) =>
    exportStatus({ ...multi, rows: { primary: { ...row, saved: true }, other } });
  expect(check(row).complete).toBe(false);
  expect(check({ ...row, copyError: 'disk full' })).toEqual({ ready: ['primary'], complete: false, error: 'disk full' });
  expect(check({ ...row, asMade: true, saved: true }).complete).toBe(true);
});
