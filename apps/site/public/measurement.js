// Only the Mac landing page can opt in. Never persist consent or forward click IDs to GitHub.
(() => {
  const panel = document.querySelector('#ad-choice');
  if (!panel || navigator.globalPrivacyControl || navigator.doNotTrack === '1') return;
  const { google, openai } = panel.dataset;
  const query = new URLSearchParams(location.search);
  const source = query.get('utm_source')?.toLowerCase();
  const paid = /^(cpc|ppc|paid|paid_search|paid_social)$/i.test(query.get('utm_medium') || '');
  const fromGoogle = ['gclid', 'wbraid', 'gbraid'].some(key => query.get(key));
  const fromOpenAI = !!query.get('oppref');
  if (fromGoogle && fromOpenAI) return;
  const provider = fromGoogle ? 'google' : fromOpenAI ? 'chatgpt' : paid ? source : null;
  const useGoogle = provider === 'google' && google;
  if (!useGoogle && !(provider === 'chatgpt' && openai)) return;

  const prompt = panel.querySelector('div');
  const stop = panel.querySelector('[data-stop]');
  panel.querySelector('strong').textContent = useGoogle ? 'Google Ads' : 'OpenAI (ChatGPT Ads)';
  panel.hidden = false;
  panel.querySelector('[data-deny]').onclick = () => { panel.hidden = true; };
  panel.querySelector('[data-allow]').onclick = () => {
    if (prompt.hidden) return;
    prompt.hidden = true;
    stop.hidden = false;
    stop.focus({ preventScroll: true });
    const script = document.createElement('script');
    script.async = true;
    let conversion, revoke;
    if (useGoogle) {
      const id = google.split('/')[0];
      window.dataLayer = window.dataLayer || [];
      function gtag() { window.dataLayer.push(arguments); }
      window.gtag = gtag;
      const denied = { ad_storage: 'denied', ad_user_data: 'denied', ad_personalization: 'denied', analytics_storage: 'denied' };
      gtag('consent', 'default', denied);
      gtag('consent', 'update', { ad_storage: 'granted', ad_user_data: 'granted' });
      gtag('js', new Date());
      gtag('config', id, { allow_ad_personalization_signals: false });
      conversion = () => gtag('event', 'conversion', { send_to: google });
      revoke = () => gtag('consent', 'update', denied);
      script.src = 'https://www.googletagmanager.com/gtag/js?id=' + id;
    } else {
      function queue() { queue.q.push(arguments); }
      queue.q = [];
      window.oaiq = queue;
      queue('consent', true);
      queue('init', { pixelId: openai });
      queue('measure', 'page_viewed', { type: 'contents', contents: [{ id: 'mac-video-editor', name: 'Mac video editor', content_type: 'page' }] });
      conversion = () => window.oaiq('measure', 'custom', { type: 'custom' }, { custom_event_name: 'github_download_click' });
      revoke = () => window.oaiq('consent', false);
      script.src = 'https://bzrcdn.openai.com/sdk/oaiq.min.js';
    }
    function click(event) {
      const link = event.target.closest('a[href]');
      if (event.defaultPrevented || !link || link.hasAttribute('data-copy') ||
          link.href !== 'https://github.com/zyziyun/reelfold/releases/latest') return;
      document.removeEventListener('click', click);
      conversion();
    }
    stop.onclick = () => {
      document.removeEventListener('click', click);
      try { revoke(); } finally { location.reload(); }
    };
    document.addEventListener('click', click);
    document.head.append(script);
  };
})();
