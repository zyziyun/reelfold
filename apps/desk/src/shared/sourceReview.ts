// A local hint for opening the file picker. The model never chooses a path.
export const asksForInsert = (text: string) => /插入|加一段|插一段|\binsert\b|insérer|加一个.*片段/i.test(text);

export type EditOp = 'ai' | 'cut' | 'speed' | 'extend' | 'tilt' | 'insert';
export interface SourceEdit {
  op: EditOp;
  start?: number;
  end?: number;
  value?: number;
  clip?: { path: string };
}
export interface SourceNote extends SourceEdit {
  id: string;
  at: number;
  text: string;
}
export interface ReviewVersion {
  path: string;
  duration: number;
  round?: number;
  notes?: SourceNote[];
  edits?: SourceEdit[];
  mapping?: { offset: number; start: number; rate: number; inserted: boolean }[];
}
export interface ReviewRow {
  id: string;
  state: 'open' | 'queued' | 'running' | 'failed' | 'done';
  error?: 'plan' | 'render' | 'interrupted';
  detail?: string;
  versions: ReviewVersion[];
  notes: SourceNote[];
}
export interface ReviewBatch {
  id: string;
  round: number;
  rows: ReviewRow[];
}
export interface ReviewData {
  revision: number;
  batches: ReviewBatch[];
}
