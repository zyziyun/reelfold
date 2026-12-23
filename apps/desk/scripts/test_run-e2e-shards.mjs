import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, readdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { parseMatrix, runShards } from './run-e2e-shards.mjs';

const matrix = n => JSON.stringify({ include: Array.from({ length: n }, (_, i) => ({
  index: i + 1, shard: `${i + 1}/${n}`, args: `--shard=${i + 1}/${n}`,
})) });

test('all partitions run after a failure and every shard retains its reports and output', t => {
  const cwd = mkdtempSync(join(tmpdir(), 'desk-native-shards-'));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  const calls = [];
  const code = runShards({ raw: matrix(4), cwd, log() {}, playwrightCli: '/fixture/cli.js',
    run(exe, args, options) {
      calls.push({ exe, args, options });
      mkdirSync(options.env.PLAYWRIGHT_BLOB_OUTPUT_DIR, { recursive: true });
      writeFileSync(join(options.env.PLAYWRIGHT_BLOB_OUTPUT_DIR, 'report.zip'), String(calls.length));
      const output = args[args.length - 1];
      mkdirSync(output, { recursive: true });
      writeFileSync(join(output, 'evidence.txt'), String(calls.length));
      return { status: calls.length === 1 ? 1 : 0 };
    } });
  assert.equal(code, 1);
  assert.deepEqual(calls.map(c => c.args[2]), ['--shard=1/4', '--shard=2/4', '--shard=3/4', '--shard=4/4']);
  assert.ok(calls.every(c => c.exe === process.execPath && c.options.env.PW_BLOB === '1'));
  assert.equal(new Set(calls.map(c => c.args.at(-1))).size, 4);
  assert.deepEqual(readdirSync(join(cwd, 'blob-report')), ['1-report.zip', '2-report.zip', '3-report.zip', '4-report.zip']);
  assert.equal(readdirSync(join(cwd, 'test-results/native')).length, 4);
});

test('selected quick-tier files are passed unchanged without a shell', () => {
  const entries = parseMatrix(JSON.stringify({ include: [{ index: 1, shard: '1/1',
    args: 'tests/e2e/settings.spec.ts tests/e2e/studio.spec.ts' }] }));
  assert.deepEqual(entries[0].args, ['tests/e2e/settings.spec.ts', 'tests/e2e/studio.spec.ts']);
});

test('empty, duplicate and incomplete partitions fail before any test is launched', () => {
  for (const include of [[], [{ index: 0, args: '' }],
    [{ index: 1, args: '--shard=1/4' }],
    [{ index: 1, args: '--shard=1/2' }, { index: 1, args: '--shard=2/2' }],
    [{ index: 1, args: '--shard=1/2' }, { index: 2, args: '--shard=1/2' }]]) {
    let invoked = false;
    assert.throws(() => runShards({ raw: JSON.stringify({ include }), run() { invoked = true; } }));
    assert.equal(invoked, false);
  }
});

test('a process that cannot start fails the job and does not suppress later shards', t => {
  const cwd = mkdtempSync(join(tmpdir(), 'desk-native-start-'));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  let calls = 0;
  assert.equal(runShards({ raw: matrix(2), cwd, log() {}, run() {
    calls++;
    return { status: calls === 1 ? null : 0, error: calls === 1 ? new Error('spawn failed') : undefined };
  } }), 1);
  assert.equal(calls, 2);
});

test('diagnostic collection failure cannot suppress later passing test partitions', t => {
  const cwd = mkdtempSync(join(tmpdir(), 'desk-native-reports-'));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  let calls = 0;
  const messages = [];
  assert.equal(runShards({ raw: matrix(2), cwd, log: line => messages.push(line), run(exe, args, options) {
    calls++;
    // A directory masquerading as a report forces copyFileSync to fail.
    mkdirSync(join(options.env.PLAYWRIGHT_BLOB_OUTPUT_DIR, 'report.zip'), { recursive: true });
    return { status: 0 };
  } }), 0);
  assert.equal(calls, 2);
  assert.equal(messages.filter(line => line.startsWith('::warning::')).length, 2);
});
