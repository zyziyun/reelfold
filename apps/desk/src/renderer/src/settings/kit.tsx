// macOS-style settings building blocks: a titled group card, a row (label + hint left, control right), segmented
// control, colour swatches, a switch (a real checkbox), a disclosure row, the one "Restart to apply" bar, a sheet.
import { type KeyboardEvent as ReactKeyboardEvent, useEffect, useState, type ReactNode } from 'react';
import { ChevronDown, ChevronRight, X } from 'lucide-react';
import { t } from '../i18n';
import { errText } from '../v4/msg';

export function Page({ title, lead, children, testId }: { title: string; lead?: string; children: ReactNode; testId?: string }) {
  return (
    <div className="s2-page" data-testid={testId}>
      <h1>{title}</h1>
      {lead && <p className="s2-lead">{lead}</p>}
      {children}
    </div>
  );
}

export function Group({ title, action, children, testId }: { title?: ReactNode; action?: ReactNode; children: ReactNode; testId?: string }) {
  return (
    <section className="s2-group" data-testid={testId}>
      {(title || action) && (
        <div className="s2-gtitle">
          <span>{title}</span>
          {action}
        </div>
      )}
      <div className="s2-card">{children}</div>
    </section>
  );
}

export function Row({ label, hint, children, icon, testId, title }: { label: ReactNode; hint?: ReactNode; children?: ReactNode; icon?: ReactNode; testId?: string; title?: string }) {
  return (
    <div className="s2-row" data-testid={testId} title={title}>
      {icon && <span className="s2-ricon">{icon}</span>}
      <div className="s2-rtext">
        <div className="s2-rlabel">{label}</div>
        {hint && <div className="s2-rhint">{hint}</div>}
      </div>
      {children !== undefined && <div className="s2-rctl">{children}</div>}
    </div>
  );
}

function moveRadio(event: ReactKeyboardEvent<HTMLDivElement>) {
  const { key, currentTarget, target } = event;
  if (!['ArrowLeft', 'ArrowUp', 'ArrowRight', 'ArrowDown'].includes(key)) return;
  const items = Array.from(currentTarget.querySelectorAll<HTMLButtonElement>('button[role="radio"]'));
  const index = items.findIndex((item) => item === target);
  if (index < 0) return;
  event.preventDefault();
  const step = key === 'ArrowLeft' || key === 'ArrowUp' ? -1 : 1;
  const next = items[(index + step + items.length) % items.length];
  next.focus();
  next.click();
}

export function Segmented<T extends string>({ label, value, options, onChange, testId }: { label?: string; value: T; options: { v: T; label: string; testId?: string; lang?: string }[]; onChange: (v: T) => void; testId?: string }) {
  return (
    <div className="s2-seg" role="radiogroup" aria-label={label} onKeyDown={moveRadio} data-testid={testId}>
      {options.map((o) => (
        <button key={o.v} role="radio" tabIndex={o.v === value ? 0 : -1} aria-checked={o.v === value} className={o.v === value ? 'on' : ''} onClick={() => o.v !== value && onChange(o.v)} data-testid={o.testId} data-v={o.v} lang={o.lang}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Swatches<T extends string>({ label, value, options, onChange }: { label?: string; value: T; options: { v: T; color: string; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div className="s2-sw" role="radiogroup" aria-label={label} onKeyDown={moveRadio}>
      {options.map((o) => (
        <button key={o.v} role="radio" tabIndex={o.v === value ? 0 : -1} aria-checked={o.v === value} aria-label={o.label} data-tip={o.label} className={o.v === value ? 'on' : ''} style={{ ['--c' as string]: o.color }} onClick={() => onChange(o.v)} data-testid={`accent-${o.v}`} />
      ))}
    </div>
  );
}

/** A switch that is a real checkbox (keyboard, screen readers and Playwright's check() all work). It flips at once;
 * the saved value catches up when the setting comes back. Use optimistic=false for controls whose displayed
 * state must acknowledge a successful save, such as permission to publish scheduled posts. */
export function Toggle({ checked, onChange, label, testId, optimistic = true, disabled = false }: { checked: boolean; onChange: (v: boolean) => void; label: string; testId?: string; optimistic?: boolean; disabled?: boolean }) {
  const [on, setOn] = useState(checked);
  useEffect(() => setOn(checked), [checked]);
  return (
    <label className={`s2-tgl ${(optimistic ? on : checked) ? 'on' : ''}`}>
      <input
        type="checkbox"
        role="switch"
        checked={optimistic ? on : checked}
        disabled={disabled}
        onChange={(e) => {
          if (optimistic) setOn(e.target.checked);
          onChange(e.target.checked);
        }}
        aria-label={label}
        data-testid={testId}
      />
      <i />
    </label>
  );
}

export function Disclosure({
  icon,
  label,
  hint,
  value,
  open,
  onToggle,
  children,
  testId,
}: {
  icon: ReactNode;
  label: string;
  hint: string;
  value?: ReactNode;
  open: boolean;
  onToggle: () => void;
  children?: ReactNode;
  testId?: string;
}) {
  return (
    <div className={`s2-disc ${open ? 'open' : ''}`} data-testid={testId}>
      <button className="s2-dhead" onClick={onToggle} aria-expanded={open}>
        <span className="s2-ricon box">{icon}</span>
        <span className="s2-rtext">
          <span className="s2-rlabel">{label}</span>
          <span className="s2-rhint">{hint}</span>
        </span>
        {value && <span className="s2-dval">{value}</span>}
        {children !== undefined ? open ? <ChevronDown className="ico" /> : <ChevronDown className="ico" style={{ transform: 'rotate(-90deg)' }} /> : <ChevronRight className="ico" />}
      </button>
      {open && children !== undefined && <div className="s2-dbody">{children}</div>}
    </div>
  );
}

export function RestartBar({ text, onRestart, testId = 'restart-bar' }: { text: string; onRestart: () => void | Promise<void>; testId?: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="s2-restart" data-testid={testId}>
      <div style={{ flex: 1, minWidth: 0 }}>
        {text}
        {error && <div className="s2-note error" role="alert" data-testid="restart-error">
          {t('s2.restart.failed')}
          <details style={{ overflowWrap: 'anywhere' }}><summary>{t('s2.si.details')}</summary>{error}</details>
        </div>}
      </div>
      <button
        className="btn primary"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            await onRestart();
          } catch (e) {
            setError(errText(e));
          } finally {
            setBusy(false);
          }
        }}
        data-testid="restart-now"
      >
        {t('s2.restart.now')}
      </button>
    </div>
  );
}

export function Sheet({ title, children, onClose, wide, testId, footer }: { title: ReactNode; children: ReactNode; onClose: () => void; wide?: boolean; testId?: string; footer?: ReactNode }) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, [onClose]);
  return (
    <div className="scrim s2-scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`s2-sheet ${wide ? 'wide' : ''}`} role="dialog" aria-label={typeof title === 'string' ? title : undefined} data-testid={testId}>
        <div className="s2-shead">
          <h2>{title}</h2>
          <button className="btn ghost icon" onClick={onClose} aria-label={t('s2.close')}>
            <X className="ico" />
          </button>
        </div>
        <div className="s2-sbody">{children}</div>
        {footer && <div className="s2-sfoot">{footer}</div>}
      </div>
    </div>
  );
}

export function Dot({ tone }: { tone: 'ok' | 'warn' | 'error' | 'off' | null }) {
  if (!tone) return null;
  return <i className={`s2-dot ${tone}`} aria-hidden />;
}
