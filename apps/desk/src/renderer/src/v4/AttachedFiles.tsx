import { useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, File as FileIcon, FileText, Folder, Image as ImageIcon, Music, Video, X } from 'lucide-react';
import { t } from '../i18n';
import { CHIP_LIMIT, groupAttachments, removeItem, summarize, type AttachItem } from '../lib/attachments';

const isImage = (p: string) => /\.(jpe?g|png|webp)$/i.test(p);

function kindIcon(p: string) {
  const e = p.toLowerCase().split('.').pop() ?? '';
  if (['mp4', 'mov', 'm4v', 'mkv', 'webm'].includes(e)) return <Video className="ico" />;
  if (['jpg', 'jpeg', 'png', 'webp', 'heic', 'heif'].includes(e)) return <ImageIcon className="ico" />;
  if (['wav', 'mp3', 'm4a', 'aac', 'flac'].includes(e)) return <Music className="ico" />;
  if (['pdf', 'docx', 'pptx', 'md', 'txt', 'srt', 'vtt'].includes(e)) return <FileText className="ico" />;
  if (!p.includes('.') || p.endsWith('/')) return <Folder className="ico" />;
  return <FileIcon className="ico" />;
}

/** a dropped folder's chip says how many files it holds */
function FolderCount({ path }: { path: string }) {
  const [n, setN] = useState<number | null>(null);
  useEffect(() => {
    let alive = true;
    void window.desk
      .countFiles?.(path)
      .then((x) => alive && setN(x))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [path]);
  return n == null ? null : (
    <span className="pair" data-testid="composer-folder-count">
      {t('cf.files', { n })}
    </span>
  );
}

/** one attached item: a video and its same-named .srt are one chip (removing it removes both) */
function FileChip({ item, onRemove }: { item: AttachItem; onRemove: () => void }) {
  return (
    <span className="file" title={item.paths.join('\n')} data-testid="composer-file" data-kind={item.kind}>
      <span className="ic">{isImage(item.path) ? <img src={window.desk.mediaUrl(item.path)} alt="" loading="lazy" /> : kindIcon(item.path)}</span>
      <span className="clamp1">{item.name}</span>
      {item.sidecar && <span className="pair">{t('cf.plusSrt')}</span>}
      {item.kind === 'folder' && <FolderCount path={item.path} />}
      <button className="x" onClick={onRemove} aria-label={t('cf.removeOne', { name: item.name })} data-testid="composer-file-remove">
        <X className="ico" />
      </button>
    </span>
  );
}

/** a few files: their chips; many (a drone card): one plain line that opens into a scrollable list */
export function AttachedFiles({ files, onChange }: { files: string[]; onChange: (f: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const items = groupAttachments(files);
  const chips = () => (
    <>
      {items.map((it) => (
        <FileChip key={it.path} item={it} onRemove={() => onChange(removeItem(files, it))} />
      ))}
    </>
  );
  if (items.length <= CHIP_LIMIT) {
    return (
      <div className="files ux-files" data-testid="composer-files">
        {chips()}
      </div>
    );
  }
  const s = summarize(files, items);
  const parts = [
    t('cf.files', { n: s.files }),
    s.videos ? t('cf.videos', { n: s.videos }) + (s.withSubs ? ` (${t('cf.withSubs', { n: s.withSubs })})` : '') : '',
    s.photos ? t('cf.photos', { n: s.photos }) : '',
    s.audio ? t('cf.audio', { n: s.audio }) : '',
    s.docs ? t('cf.docs', { n: s.docs }) : '',
    s.subs ? t('cf.subs', { n: s.subs }) : '',
    s.folders ? t('cf.folders', { n: s.folders }) : '',
    s.other ? t('cf.other', { n: s.other }) : '',
  ].filter(Boolean);
  return (
    <div className={`ux-files many ${open ? 'open' : ''}`} data-testid="composer-files">
      <div className="ux-files-sum">
        <button className="ux-files-toggle" onClick={() => setOpen((o) => !o)} aria-expanded={open} data-tip={t(open ? 'cf.hide' : 'cf.show')} data-testid="composer-files-toggle">
          {open ? <ChevronDown className="ico" /> : <ChevronRight className="ico" />}
          <span className="lines">
            {s.dir && (
              <span className="dir">
                <Folder className="ico" />
                <span className="clamp1">{s.dir}</span>
              </span>
            )}
            <span className="tx" data-testid="composer-files-summary">
              {parts.join(' · ')}
            </span>
          </span>
        </button>
        <button className="ux-files-clear" onClick={() => onChange([])} data-testid="composer-files-clear">
          {t('cf.removeAll')}
        </button>
      </div>
      {open && (
        <div className="files ux-files-list" data-testid="composer-files-list">
          {chips()}
        </div>
      )}
    </div>
  );
}
