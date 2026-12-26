import { ArrowUpRight, Film, Scissors, Video } from 'lucide-react';
import { useEffect } from 'react';
import { useCreateEnabled } from '../create/flag';
import { t } from '../i18n';
import { useLoad } from '../lib/engine';
import { href } from '../lib/router';
import { pickImport } from './imports/Import';

function ReviewProgress({ id }: { id: string }) {
  const { data, reload } = useLoad(async (client) => (await client.reviewProgress(id)).progress, [id]);
  useEffect(() => {
    if (!data?.working) return;
    const timer = window.setTimeout(reload, 3500);
    return () => clearTimeout(timer);
  }, [data, reload]);
  if (!data) return <>{t('sr.homeHint')}</>;
  return <>{t('sr.round', { n: data.round })} · {data.seen} / {data.total} · {t(data.working ? 'sr.homeWorking' : data.seen === data.total ? 'sr.homeResults' : 'sr.homeResume')}</>;
}

export function HomeTools() {
  const create = useCreateEnabled();
  const id = localStorage.getItem('review-batch');
  return (
    <div className="home-tools" data-testid="home-tools">
      <a className="home-tool review" href={href({ name: 'source-review' })} data-testid="source-review">
        <Scissors aria-hidden />
        <span><strong>{t('sr.title')}</strong><small>{id ? <ReviewProgress id={id} /> : t('sr.homeHint')}</small></span>
        <ArrowUpRight aria-hidden />
      </a>
      {create && (
        <a className="home-tool" href={href({ name: 'create', path: ['record'] })} data-tip={t('create.start.recordTip')} data-testid="composer-record">
          <Video aria-hidden />
          <span><strong>{t('st.record')}</strong><small>{t('sr.homeRecord')}</small></span>
          <ArrowUpRight aria-hidden />
        </a>
      )}
      <button type="button" className="home-tool" data-testid="home-import" onClick={() => void pickImport()}>
        <Film aria-hidden />
        <span><strong>{t('sr.homeEdit')}</strong><small>{t('sr.homeEditHint')}</small></span>
        <ArrowUpRight aria-hidden />
      </button>
    </div>
  );
}
