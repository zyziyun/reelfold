export interface ExportRun {
  job: string | null;
  targets: string[];
  /** asMade: the clip's own file, current as it is (nothing rendered); saved: copied into ``dir`` */
  rows: Record<string, { stage: string; progress: number; done: boolean; file?: string; asMade?: boolean; saved?: boolean; copyError?: string }>;
  state: 'running' | 'done' | 'stopped' | 'failed';
  error?: string;
  started: number;
  /** "Save to": the folder each finished file is copied into (null: it stays in the project folder) */
  dir?: string | null;
}

export function exportStatus(run: ExportRun) {
  const ready = run.targets.filter((tg) => {
    const row = run.rows[tg];
    return row?.done && row.file && (!run.dir || row.saved);
  });
  const error = Object.values(run.rows).find((row) => row.copyError)?.copyError;
  const complete = run.state === 'done' && ready.length > 0 && ready.length === run.targets.length && !error;
  return { ready, complete, error };
}
