import { spawnSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, readdirSync, rmSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const require = createRequire(import.meta.url);

export function parseMatrix(raw) {
  const { include } = JSON.parse(raw);
  if (!Array.isArray(include) || !include.length) throw new Error('No e2e shards selected');
  const seen = new Set();
  const entries = include.map(entry => {
    if (!Number.isInteger(entry.index) || seen.has(entry.index)) throw new Error('Invalid or duplicate shard index');
    seen.add(entry.index);
    if (typeof entry.args !== 'string' || !entry.args.trim()) throw new Error('Empty e2e shard arguments');
    return { ...entry, args: entry.args.trim().split(/\s+/) };
  });
  const full = entries.map(entry => entry.args.length === 1 && /^--shard=(\d+)\/(\d+)$/.exec(entry.args[0]));
  if (full.some(Boolean)) {
    const n = Number(full.find(Boolean)[2]);
    if (entries.length !== n || full.some(match => !match || Number(match[2]) !== n)
        || new Set(full.map(match => Number(match[1]))).size !== n
        || full.some(match => Number(match[1]) < 1 || Number(match[1]) > n)) {
      throw new Error('Incomplete e2e shard partition');
    }
  }
  return entries;
}

export function runShards({ raw, cwd = process.cwd(), run = spawnSync,
  playwrightCli = require.resolve('@playwright/test/cli'), log = console.log }) {
  const entries = parseMatrix(raw);
  const reports = join(cwd, 'blob-report');
  const isolatedReports = join(cwd, 'blob-shards-native');
  const results = join(cwd, 'test-results', 'native');
  for (const dir of [reports, isolatedReports, results]) rmSync(dir, { recursive: true, force: true });
  mkdirSync(reports, { recursive: true });
  let failed = false;
  for (const entry of entries) {
    const blobDir = join(isolatedReports, String(entry.index));
    const output = join(results, String(entry.index));
    log(`::group::Native macOS e2e ${entry.shard}`);
    let status;
    try {
      const result = run(process.execPath, [playwrightCli, 'test', ...entry.args, '--output', output], {
        cwd, stdio: 'inherit',
        env: { ...process.env, PW_BLOB: '1', PLAYWRIGHT_BLOB_OUTPUT_DIR: blobDir },
      });
      status = result.status;
      if (result.error) log(String(result.error));
    } catch (error) {
      log(String(error));
    }
    failed ||= status !== 0;
    // Each invocation owns a report directory; later shards cannot erase earlier reports or failure evidence.
    try {
      for (const file of existsSync(blobDir) ? readdirSync(blobDir) : []) {
        if (file.endsWith('.zip')) copyFileSync(join(blobDir, file), join(reports, `${entry.index}-${file}`));
      }
    } catch (error) {
      // Report collection is diagnostic, just like the workflow's continue-on-error artifact upload.
      log(`::warning::Could not collect shard ${entry.shard} report: ${error}`);
    }
    log(`Shard ${entry.shard}: ${status === 0 ? 'passed' : 'failed'}`);
    log('::endgroup::');
  }
  return failed ? 1 : 0;
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  process.exitCode = runShards({ raw: process.env.E2E_MATRIX });
}
