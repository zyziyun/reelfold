// A combined getUserMedia failure does not identify which device is missing.
// Keep an exact constraint for the surviving input before trying both defaults.
export async function openInputs(
  want: { cam?: string | null; mic?: string | null },
  ask: (cam: string | null, mic: string | null) => Promise<MediaStream>,
  active: () => boolean,
): Promise<MediaStream | null> {
  const { cam = null, mic = null } = want;
  const attempts: [string | null, string | null][] = [[cam, mic]];
  if (cam && mic) attempts.push([null, mic], [cam, null]);
  if (cam || mic) attempts.push([null, null]);
  for (const [video, audio] of attempts) {
    if (!active()) return null;
    try {
      return await ask(video, audio);
    } catch (error) {
      if ((!video && !audio) || !['NotFoundError', 'OverconstrainedError'].includes((error as Error).name)) throw error;
    }
  }
  return null;
}
