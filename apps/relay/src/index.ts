// Reelfold phone companion relay: a Cloudflare Worker on https://remote.reelfold.com (custom domain, wrangler.jsonc).
//
//   GET /v1/desk/<computer id>                    WebSocket from the desktop app (it proves the id with its secret)
//   GET /v1/phone/<computer id>/<device id>       WebSocket from a phone
//   GET /v1/health                                "ok"
//   everything else                               the phone web app (static assets, built from apps/desk/src/remote)
//
// Messages are sealed end to end (apps/desk/src/shared/companion/protocol.ts): the relay passes strings along and
// keeps no message, no IP address and no request log (observability off). Durable Object per computer: computer.ts.
import { ID_RE } from '../../desk/src/shared/companion/protocol';
import type { Env } from './cf';

export { Computer } from './computer';
export type { Env } from './cf';

const text = (body: string, status = 200) => new Response(body, { status, headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' } });

export async function handle(req: Request, env: Env): Promise<Response> {
  const url = new URL(req.url);
  if (url.pathname === '/v1/health') return text('ok');
  const m = /^\/v1\/(desk)\/([^/]+)$/.exec(url.pathname) ?? /^\/v1\/(phone)\/([^/]+)\/([^/]+)$/.exec(url.pathname);
  if (url.pathname.startsWith('/v1/')) {
    if (!m || !ID_RE.test(m[2]) || (m[1] === 'phone' && !ID_RE.test(m[3]))) return text('not found', 404);
    if (req.method !== 'GET' || req.headers.get('upgrade')?.toLowerCase() !== 'websocket') return text('expected a WebSocket', 426);
    const q = new URL('https://computer/connect');
    q.searchParams.set('cid', m[2]);
    q.searchParams.set('role', m[1]);
    if (m[3]) q.searchParams.set('device', m[3]);
    const stub = env.COMPUTER.get(env.COMPUTER.idFromName(m[2]));
    return stub.fetch(new Request(q.toString(), { headers: { upgrade: 'websocket' } }));
  }
  if (env.ASSETS) return env.ASSETS.fetch(req);
  return text('not found', 404);
}

export default { fetch: handle };
