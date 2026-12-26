import { selectedVersion, type ReviewRow } from '../../../shared/sourceReview';

export const composerKey = 'v4.composer';
export const reviewable = (file: string) => /\.(mp4|mov|m4v|mkv|webm|heic|heif|jpe?g|png|webp)$/i.test(file);

export function readDraft() {
  try {
    const draft = JSON.parse(sessionStorage.getItem(composerKey) ?? '{}');
    if (draft && typeof draft === 'object' && !Array.isArray(draft)) return draft as {
      prompt?: string;
      files?: string[];
      originItem?: string;
    };
  } catch {
    // Older builds may have left an incomplete draft.
  }
  return {};
}

// Replace just the media from this batch. Preserve unrelated attachments and the order of the draft.
// A second handoff after another pass must replace the previous render as well as the raw input.
export function reviewedFiles(files: string[], rows: ReviewRow[]) {
  const versions = new Map<string, string | undefined>();
  const kept: string[] = [];
  for (const row of rows) {
    const path = row.state === 'done' ? selectedVersion(row).path : undefined;
    if (path) kept.push(path);
    for (const version of row.versions) versions.set(version.path, path);
  }
  const next = files.flatMap((f) => (versions.has(f) ? versions.get(f) || [] : f));
  return [...new Set([...next, ...kept])];
}
