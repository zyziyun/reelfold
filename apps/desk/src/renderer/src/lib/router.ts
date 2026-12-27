import { useEffect, useState } from 'react';
import { createEnabled, experimentalEnabled } from '../create/flag';
import { studioEnabled } from './studioFlag';

// Hash routes (v0.4): #/ home · #/inbox · #/projects · #/p/<id>[/<tab>] · #/p/<id>/clip/<clip> (editor)
//   · #/p/<id>/focus (full-screen review) · #/publish · #/publish/accounts (publishing accounts) · #/settings
//   · #/numbers (her own numbers, kept on this Mac) · #/b/<id>/publish (a batch's publish step) · #/welcome.
// Old links land on the pages that replaced them: #/work[/<id>] and #/batches on the projects, the retired batch
// tools #/b/<id>/board|review|deliver|job/<job> on that project's page, #/metrics on #/numbers, #/clients and #/new
// on Home.
export type ProjectTab = 'clips' | 'review' | 'deliver' | 'history' | 'files';
export type Route =
  /** #/studio[/<project>[/<clip>]]: every video in one list, one page per video (the Studio flag; with it on, Home,
   * the Inbox, All projects, a project's clips and the clip editor land here) */
  | { name: 'studio'; id?: string; clip?: string }
  | { name: 'source-review' }
  | { name: 'home' }
  | { name: 'inbox' }
  | { name: 'projects' }
  | { name: 'project'; id: string; tab?: ProjectTab }
  | { name: 'clip'; id: string; clip: string }
  | { name: 'focus'; id: string }
  | { name: 'calendar' }
  | { name: 'channels' }
  /** #/publish/post/<id>: "Time to post" for one scheduled post (fill its upload page, she presses Publish) */
  | { name: 'postNow'; id: string }
  /** #/settings[/<section>[/<sub>]]: a section of the settings registry (settings/registry.ts) */
  | { name: 'settings'; section?: string; sub?: string }
  | { name: 'aiAccounts'; focus?: string }
  /** #/numbers: "Your numbers", the local value ledger (lib/ledger.ts); #/metrics lands here */
  | { name: 'numbers' }
  | { name: 'welcome' }
  | { name: 'publish'; batch: string }
  /** Create page (flag-gated; the sub-path is parsed in create/routes.ts) */
  | { name: 'create'; path: string[] };

const ID = /^[0-9a-f]{12}$/;
const TABS: ProjectTab[] = ['clips', 'review', 'deliver', 'history', 'files'];

/** `#/p/<id>/clip/<clip>?t=2.5&triage=1` -> {t: '2.5', triage: '1'} (the part after `?`; routes ignore it). */
export function routeQuery(hash: string = typeof location !== 'undefined' ? location.hash : ''): Record<string, string> {
  const q = hash.indexOf('?');
  return q < 0 ? {} : Object.fromEntries(new URLSearchParams(hash.slice(q + 1)));
}

export function parseRoute(hash: string): Route {
  const p = hash.replace(/^#\/?/, '').replace(/\?.*$/, '').split('/').filter(Boolean).map((x) => {
    try {
      return decodeURIComponent(x);
    } catch {
      return x;
    }
  });
  // The Studio's Needs You list groups by clip. A review thread needs its own
  // selection when several people leave feedback on that same clip.
  if (p[0] === 'inbox' && p[1] === 'review') return { name: 'inbox' };
  const r = parseOwn(p);
  return studioEnabled() ? toStudio(r) : r.name === 'studio' ? { name: 'home' } : r;
}

/** With the Studio on, the pages it replaces open in it (the filter / selection ride along in the query): the Inbox
 * is its Needs you filter, All projects its whole list. Home stays Home (the landing: triage, the list is the
 * workbench). */
export function toStudio(r: Route): Route {
  switch (r.name) {
    case 'inbox':
    case 'projects':
      return { name: 'studio' };
    case 'project':
      return r.tab ? r : { name: 'studio', id: r.id };
    case 'clip':
      return { name: 'studio', id: r.id, clip: r.clip };
    default:
      return r;
  }
}

function parseOwn(p: string[]): Route {
  if (!p.length || p[0] === 'home') return { name: 'home' };
  if (p[0] === 'studio') return p[1] && ID.test(p[1]) ? (p[2] ? { name: 'studio', id: p[1], clip: p[2] } : { name: 'studio', id: p[1] }) : { name: 'studio' };
  if (p[0] === 'source-review') return { name: 'source-review' };
  if (p[0] === 'inbox') return { name: 'inbox' };
  if (p[0] === 'projects' || p[0] === 'batches') return { name: 'projects' };
  if (p[0] === 'work') return p[1] && ID.test(p[1]) ? { name: 'project', id: p[1] } : { name: 'projects' };
  if (p[0] === 'p' && p[1] && ID.test(p[1])) {
    if (p[2] === 'clip' && p[3]) return { name: 'clip', id: p[1], clip: p[3] };
    if (p[2] === 'focus') return { name: 'focus', id: p[1] };
    return { name: 'project', id: p[1], tab: TABS.includes(p[2] as ProjectTab) ? (p[2] as ProjectTab) : undefined };
  }
  if (p[0] === 'publish') return p[1] === 'accounts' ? { name: 'channels' } : p[1] === 'post' && p[2] && ID.test(p[2]) ? { name: 'postNow', id: p[2] } : { name: 'calendar' };
  if (p[0] === 'new' || p[0] === 'clients') return { name: 'home' }; // the retired batch form and client list
  if (p[0] === 'create') {
    if (!createEnabled()) return { name: 'home' };
    // planning a new AI-generated series is experimental; a series she already has still opens
    if (p[1] === 'new' && !experimentalEnabled()) return { name: 'home' };
    return { name: 'create', path: p.slice(1, 5) };
  }
  if (p[0] === 'settings') return p[1] === 'ai' ? { name: 'aiAccounts', focus: p[2] } : p[1] ? { name: 'settings', section: p[1], sub: p[2] } : { name: 'settings' };
  if (p[0] === 'numbers' || p[0] === 'metrics') return { name: 'numbers' };
  if (p[0] === 'welcome') return { name: 'welcome' };
  if (p[0] === 'b' && p[1]) {
    if (p[2] === 'publish') return { name: 'publish', batch: p[1] };
    // the old per-batch board / review / job / deliver pages: the project's own page has its clips and review
    return ID.test(p[1]) ? { name: 'project', id: p[1] } : { name: 'projects' };
  }
  return { name: 'home' };
}

export function href(r: Route): string {
  if (studioEnabled() && r.name !== 'studio') {
    const s = toStudio(r);
    if (s.name === 'studio') return href(s) + (r.name === 'inbox' ? '?f=you' : r.name === 'projects' ? '?f=all' : '');
  }
  switch (r.name) {
    case 'studio':
      return `#/studio${r.id ? `/${r.id}${r.clip ? `/${encodeURIComponent(r.clip)}` : ''}` : ''}`;
    case 'source-review':
      return '#/source-review';
    case 'home':
      return '#/';
    case 'settings':
      return `#/settings${r.section ? `/${encodeURIComponent(r.section)}${r.sub ? `/${encodeURIComponent(r.sub)}` : ''}` : ''}`;
    case 'inbox':
    case 'projects':
    case 'numbers':
    case 'welcome':
      return `#/${r.name}`;
    case 'calendar':
      return '#/publish';
    case 'channels':
      return '#/publish/accounts';
    case 'postNow':
      return `#/publish/post/${r.id}`;
    case 'aiAccounts':
      return r.focus ? `#/settings/ai/${encodeURIComponent(r.focus)}` : '#/settings/ai';
    case 'project':
      // with the Studio, a project's own page (its details: clips, review, history, files) is always a tab
      return `#/p/${r.id}${r.tab && (r.tab !== 'clips' || studioEnabled()) ? `/${r.tab}` : ''}`;
    case 'clip':
      return `#/p/${r.id}/clip/${encodeURIComponent(r.clip)}`;
    case 'focus':
      return `#/p/${r.id}/focus`;
    case 'create':
      if (r.path[0] === 'settings') return '#/settings/video';
      return r.path.length ? `#/create/${r.path.map(encodeURIComponent).join('/')}` : '#/create';
    case 'publish':
      return `#/b/${r.batch}/publish`;
    default:
      return '#/';
  }
}

export function go(r: Route) {
  location.hash = href(r);
}

export function useRoute(): Route {
  const [r, setR] = useState(() => parseRoute(location.hash));
  useEffect(() => {
    const on = () =>
      setR((prev) => {
        const next = parseRoute(location.hash);
        return JSON.stringify(next) === JSON.stringify(prev) ? prev : next; // a query change keeps the screen
      });
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  return r;
}

/** The query of the current hash, updated on every navigation. */
export function useRouteQuery(): Record<string, string> {
  const [q, setQ] = useState(() => routeQuery());
  useEffect(() => {
    const on = () => setQ(routeQuery());
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  return q;
}
