// Settings › Phone: use Reelfold from your phone (main/companion). One switch, a QR code to add a phone, the paired
// phones with Remove, and an Advanced field for a self-hosted relay. The status comes from main ('phone:status').
import { useEffect, useMemo, useState } from 'react';
import { Smartphone } from 'lucide-react';
import qrcode from 'qrcode-generator';
import type { CompanionStatus } from '../../../shared/companion/types';
import { t } from '../i18n';
import { agoText } from '../lib/liveStatus';
import { errText } from '../v4/msg';
import { useUi } from '../v4/ui';
import { Dot, Group, Page, Row, Toggle } from './kit';

/** The QR code as an SVG path (dark modules only; the card behind it stays the light surface). */
export function qrPath(text: string): { d: string; n: number } {
  const q = qrcode(0, 'M');
  q.addData(text);
  q.make();
  const n = q.getModuleCount();
  let d = '';
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (q.isDark(r, c)) d += `M${c} ${r}h1v1h-1z`;
  return { d, n };
}

function Qr({ text }: { text: string }) {
  const { d, n } = useMemo(() => qrPath(text), [text]);
  // 4 modules of quiet zone; dark modules in the text colour on the always-light card (scanners need dark on light)
  return (
    <svg className="ph-qr" viewBox={`-4 -4 ${n + 8} ${n + 8}`} role="img" aria-label={t('ph.scan')} data-testid="phone-qr" data-link={text}>
      <rect x={-4} y={-4} width={n + 8} height={n + 8} fill="var(--qr-light)" />
      <path d={d} fill="var(--qr-dark)" shapeRendering="crispEdges" />
    </svg>
  );
}

function ago(ms: number | null): string {
  if (!ms) return '';
  return agoText(Math.max(1, (Date.now() - ms) / 1000));
}

export function PhoneSection() {
  const ui = useUi();
  const [st, setSt] = useState<CompanionStatus | null>(null);
  const [now, setNow] = useState(Date.now());
  const [relay, setRelay] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void window.desk.phone.status().then((s) => {
      setSt(s);
      setRelay(s.relayUrl);
    });
    const off = window.desk.on('phone:status', (s) => setSt(s as CompanionStatus));
    const tick = setInterval(() => setNow(Date.now()), 5000);
    return () => {
      off();
      clearInterval(tick);
    };
  }, []);

  const run = async (f: () => Promise<CompanionStatus>) => {
    setBusy(true);
    try {
      setSt(await f());
    } catch (e) {
      ui.toast(errText(e), { error: true });
    } finally {
      setBusy(false);
    }
  };

  if (!st) return <Page title={t('ph.nav')} lead={t('ph.lead')} testId="settings-phone" children={null} />;
  const pairing = st.pairing && st.pairing.expires > now ? st.pairing : null;
  const mins = pairing ? Math.max(1, Math.ceil((pairing.expires - Date.now()) / 60_000)) : 0;
  const tone = !st.on ? 'off' : st.relay === 'online' ? 'ok' : st.relay === 'offline' ? 'error' : 'warn';
  const state = !st.on ? null : st.relay === 'online' ? t('ph.relay.online') : st.relay === 'offline' ? t('ph.relay.offline', { why: st.error ?? '' }) : t('ph.relay.connecting');

  return (
    <Page title={t('ph.nav')} lead={t('ph.lead')} testId="settings-phone">
      <Group>
        <Row label={t('ph.use')} hint={t('ph.useHint')} testId="phone-use-row">
          <Toggle checked={st.on} label={t('ph.use')} onChange={(on) => void run(() => window.desk.phone.set(on))} testId="phone-use" />
        </Row>
        {state && (
          <Row label={<span className="row" style={{ gap: 8 }}><Dot tone={tone} /> <span data-testid="phone-relay-state" data-state={st.relay}>{state}</span></span>} />
        )}
      </Group>

      {st.on && (
        <Group title={t('ph.add')}>
          {pairing ? (
            <div className="ph-pair" data-testid="phone-pairing">
              <Qr text={pairing.link} />
              <div className="ph-pair-text">
                <p className="ph-pair-title">{t('ph.scan')}</p>
                <p className="muted">{t('ph.addHint')}</p>
                <p className="muted small" data-testid="phone-expires">{t('ph.expires', { n: mins })}</p>
                <div className="row" style={{ gap: 8 }}>
                  <button className="btn" onClick={() => void window.desk.copyText(pairing.link).then(() => ui.toast(t('ph.copied')))} data-testid="phone-copy">
                    {t('ph.copyLink')}
                  </button>
                  <button className="btn ghost" onClick={() => void run(() => window.desk.phone.cancelPair())} data-testid="phone-cancel">
                    {t('ph.cancel')}
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <Row label={t('ph.add')} hint={st.pairing ? t('ph.expired') : t('ph.addHint')} icon={<Smartphone className="ico" />}>
              <button className="btn primary" disabled={busy || st.relay !== 'online'} onClick={() => void run(() => window.desk.phone.pair())} data-testid="phone-add">
                {st.pairing ? t('ph.newCode') : t('ph.add')}
              </button>
            </Row>
          )}
        </Group>
      )}

      <Group title={t('ph.phones')} testId="phone-list">
        {st.phones.length === 0 ? (
          <Row label={<span className="muted">{t('ph.none')}</span>} />
        ) : (
          st.phones.map((p) => (
            <Row
              key={p.id}
              label={p.name}
              icon={<Dot tone={p.online ? 'ok' : 'off'} />}
              hint={p.online ? t('ph.online') : p.lastSeen ? t('ph.lastSeen', { when: ago(p.lastSeen) }) : t('ph.paired', { when: ago(p.pairedAt) })}
              testId="phone-row"
            >
              <button
                className="btn"
                onClick={() => window.confirm(t('ph.removeAsk', { name: p.name })) && void run(() => window.desk.phone.remove(p.id))}
                data-testid="phone-remove"
              >
                {t('ph.remove')}
              </button>
            </Row>
          ))
        )}
      </Group>

      <Group title={t('ph.advanced')}>
        <Row label={t('ph.relayUrl')} hint={t('ph.relayUrlHint')}>
          <div className="row" style={{ gap: 8 }}>
            <input className="input" style={{ width: 260 }} value={relay} onChange={(e) => setRelay(e.target.value)} spellCheck={false} data-testid="phone-relay-url" />
            <button className="btn" disabled={busy || relay.trim() === st.relayUrl} onClick={() => void run(() => window.desk.phone.set(st.on, relay.trim()))} data-testid="phone-relay-save">
              {t('ph.relaySave')}
            </button>
          </div>
        </Row>
      </Group>
    </Page>
  );
}
