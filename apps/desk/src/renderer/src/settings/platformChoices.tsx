// The starter export targets (first run, Settings › General default platforms) and the row of toggles that picks them.
import { STARTER_TARGETS, orderPlatforms } from '../../../shared/platforms';
import { tk } from '../i18n';

/** What a project can export for, from the shared starter list. */
export const PLATFORM_CHOICES = STARTER_TARGETS.map((id) => ({ id, label: `platform.${id.replace(':', '-')}` }));

export function PlatformToggles({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  return (
    <div className="tabs" role="group">
      {PLATFORM_CHOICES.map((p) => (
        <button
          key={p.id}
          type="button"
          aria-pressed={value.includes(p.id)}
          className={`tab ${value.includes(p.id) ? 'on' : ''}`}
          onClick={() => onChange(orderPlatforms(value.includes(p.id) ? value.filter((y) => y !== p.id) : [...value, p.id]))}
        >
          {tk(p.label)}
        </button>
      ))}
    </div>
  );
}
