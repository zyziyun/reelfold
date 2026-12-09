// The phone web app (served by the relay at https://remote.reelfold.com): see App.tsx and client.ts.
import { createRoot } from 'react-dom/client';
import { getLang, setLang } from '../renderer/src/i18n';
import { applyTheme } from '../renderer/src/theme/tokens';
import { App } from './App';
import { RemoteClient } from './client';
import './remote.css';

const nav = navigator.language || 'en';
setLang(/^zh/i.test(nav) ? 'zh-CN' : /^fr/i.test(nav) ? 'fr' : 'en');
document.documentElement.lang = getLang();
applyTheme('notebook-light', document.documentElement, 'teal');

const client = new RemoteClient();
createRoot(document.getElementById('root')!).render(<App c={client} />);
void client.start();

// installable app shell (offline: the last loaded page, then "your computer is offline")
if ('serviceWorker' in navigator && location.protocol === 'https:') void navigator.serviceWorker.register('/sw.js').catch(() => undefined);
