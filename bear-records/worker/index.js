const game = 'https://madebysourasith-sudo.github.io/le-lac-aux-lanternes/';
const publicOrigin = new URL(game).origin;
const best = 'SELECT name, cleared AS level FROM rink_runs ORDER BY cleared DESC, updated LIMIT 1';
const topTen = `SELECT r.name, r.cleared AS level
FROM rink_runs AS r
WHERE r.run = (
    SELECT p.run FROM rink_runs AS p WHERE p.name = r.name
    ORDER BY p.cleared DESC, p.updated ASC LIMIT 1
)
ORDER BY r.cleared DESC, r.updated ASC LIMIT 10`;
const nextStamp = 'COALESCE((SELECT MAX(updated) FROM rink_runs), 0) + 1';

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/') return Response.redirect(game, 302);
    if (url.pathname !== '/api/record') return new Response(null, {status: 404});
    const origin = request.headers.get('Origin');
    const headers = {
      'Cache-Control': 'no-store',
      'Vary': 'Origin',
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type',
      'Access-Control-Max-Age': '600'
    };
    if (origin && origin !== publicOrigin && origin !== url.origin) return new Response(null, {status: 403});
    if (origin) headers['Access-Control-Allow-Origin'] = origin;
    const json = (data, status = 200) => Response.json(data, {status, headers});
    if (request.method === 'OPTIONS') return new Response(null, {status: 204, headers});
    if (request.method === 'GET') {
      if (url.searchParams.get('top') === '10') {
        const {results: leaders} = await env.DB.prepare(topTen).all();
        return json({record: leaders[0] ?? null, leaders});
      }
      return json({record: await env.DB.prepare(best).first()});
    }
    if (request.method !== 'POST') return json({}, 405);
    if (request.headers.get('Content-Type')?.split(';')[0] !== 'application/json') return json({}, 415);
    if (Number(request.headers.get('Content-Length')) > 1024) return json({}, 413);
    const bytes = await request.text();
    if (bytes.length > 1024) return json({}, 413);
    let entry;
    try { entry = JSON.parse(bytes); } catch { return json({}, 400); }
    if (!entry || typeof entry.name !== 'string' || typeof entry.run !== 'string') return json({}, 400);
    const name = entry.name.normalize('NFC').trim().replace(/\s+/gu, ' ');
    const {level, run} = entry;
    if (!name || [...name].length > 24 || /[\p{Cc}\p{Cf}]/u.test(name) ||
        !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(run) ||
        !Number.isSafeInteger(level) || level < 1 || level > 2147483647) return json({}, 400);

    // D1 executes the batch as one transaction. Replaying a clear preserves the tie order.
    const db = env.DB;
    const [, , acknowledgement, leaderboard] = await db.batch([
      db.prepare(`INSERT INTO rink_runs(run,name,cleared,updated)
        SELECT ?,?,1,${nextStamp} WHERE ? = 1 ON CONFLICT(run) DO NOTHING`).bind(run,name,level),
      db.prepare(`UPDATE rink_runs SET cleared=?, updated=${nextStamp}
        WHERE run=? AND name=? AND cleared=?`).bind(level,run,name,level-1),
      db.prepare('SELECT name, cleared FROM rink_runs WHERE run=?').bind(run),
      db.prepare(best)
    ]);
    const saved = acknowledgement.results[0];
    if (!saved || saved.name !== name || saved.cleared < level) return json({cleared: saved?.cleared ?? 0},409);
    return json({cleared: saved.cleared, record: leaderboard.results[0]});
  }
};
