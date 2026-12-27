import { useEffect, useState } from 'react';
import { LoaderCircle } from 'lucide-react';
import type { EngineClient } from '../../../shared/engineClient';
import { t } from '../i18n';
import './SourceReview.import.css';

export function reviewImport(files: string[]) {
  return { id: crypto.randomUUID(), total: new Set(files).size };
}

export type ReviewImport = ReturnType<typeof reviewImport>;

export function ReadingFootage({ job, client }: { job: ReviewImport; client: EngineClient }) {
  const [count, setCount] = useState(0);
  useEffect(() => {
    let disposed = false;
    let timer: number;
    async function read() {
      try {
        const { done } = await client.sourceReading(job.id);
        if (!disposed) setCount((prev) => Math.max(prev, done));
      } catch {
        // Older engines only report completion through the import itself.
      } finally {
        if (!disposed) timer = window.setTimeout(read, 400);
      }
    }
    timer = window.setTimeout(read, 400);
    return () => {
      disposed = true;
      window.clearTimeout(timer);
    };
  }, [job.id, client]);
  return (
    <div className="sr-importing" role="status" data-testid="sr-loading">
      <div>
        <LoaderCircle size={19} />
        <b>{t('sr.loading')}</b>
        <span>{count} / {job.total}</span>
      </div>
      <progress value={count} max={job.total} aria-label={t('sr.loading')} />
      <small>{t('sr.importing')}</small>
    </div>
  );
}
