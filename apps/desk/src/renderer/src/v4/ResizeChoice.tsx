// A different canvas needs a new composition, or a cover for the unchanged video. Asked only for a shape the clip
// has not got (a file or an export of it); never removes a version (dogfood 2026-12-08: "Keep the video" removed the
// clip's 9:16 exports and exported nothing). From Export, "Keep the video" still exports the rest.
import { useRef, useState } from 'react';
import type { EditOp, OutputDoc } from '../../../shared/v04';
import { Modal } from '../components/ui';
import { t } from '../i18n';
import { useEngine } from '../lib/engine';
import { hasShape } from '../lib/exportTargets';
import { targetAspect } from '../lib/versions';
import { errText } from './msg';
import { newVideo, useUi } from './ui';

type Edit = (ops: EditOp[], undoToast?: boolean) => Promise<boolean>;
export function useResizeChoice(doc: OutputDoc, edit: Edit) {
  const { client } = useEngine();
  const ui = useUi();
  const [target, setTarget] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // what goes on once the cover is adapted (Export: the other platforms), else nothing
  const then = useRef<(() => void) | null>(null);
  const aspect = target ? targetAspect(target) : null;
  const remake = async () => {
    if (!client || !aspect) return;
    setBusy(true);
    try {
      const source = await client.remakeSources(doc.item);
      location.hash = '#/studio';
      newVideo();
      ui.setDropped(source.inputs);
      ui.setPrefill(t('resize.brief', { title: doc.title, aspect }), true, doc.item);
      then.current = null;
      setTarget(null);
    } catch (e) { ui.toast(errText(e), { error: true }); }
    finally { setBusy(false); }
  };
  const cover = async () => {
    if (!aspect) return;
    setBusy(true);
    try {
      const ops: EditOp[] = [{ op: 'cover', t: doc.cover_edit?.t ?? 0, text: `${doc.title}\n${t('resize.watchOriginal')}`, style: 'card', aspect } as EditOp];
      if (await edit(ops, true)) {
        setTarget(null);
        const go = then.current;
        then.current = null;
        go?.();
      }
    } catch (e) { ui.toast(errText(e), { error: true }); }
    finally { setBusy(false); }
  };
  return {
    /** ``after``: what goes on when she keeps the video (the export of the other platforms) */
    choose: (v: string, after?: () => void) => ((then.current = after ?? null), setTarget(v)),
    intercept: (ops: EditOp[]) => {
      const x = ops.find((op) => op.op === 'export_add' && targetAspect(op.target) && !hasShape(doc, targetAspect(op.target)));
      if (!x || x.op !== 'export_add') return false;
      setTarget(x.target);
      return true;
    },
    dialog: target && <Modal title={t('resize.title', { aspect: aspect ?? target })} onClose={() => !busy && ((then.current = null), setTarget(null))}>
      <div className="col" style={{ padding: 20, gap: 14 }} data-testid="resize-choice">
        <p>{t('resize.help')}</p>
        <button className="btn primary" disabled={busy} onClick={() => void remake()} data-testid="resize-remake">{t('resize.remake')}</button>
        <p className="muted small">{t('resize.remakeHelp')}</p>
        <button className="btn" disabled={busy || doc.caps.cover === false} onClick={() => void cover()} data-testid="resize-cover">{t('resize.cover')}</button>
        <p className="muted small">{t('resize.coverHelp')}</p>
        <button className="btn ghost" disabled={busy} onClick={() => ((then.current = null), setTarget(null))}>{t('resize.cancel')}</button>
      </div>
    </Modal>,
  };
}
