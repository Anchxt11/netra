// NETRA's gateway: the part that isn't plain nginx. It runs inside nginx (njs, nginx's own scripting module).
//
//   sync()      every two seconds: tell NETRA what is in force here and what it stopped, get the approved list back
//   approved()  for every request: what was approved for this visitor's address ("", "slow" or "block")
//   blocked()   the answer a blocked visitor gets
//   slowed()    the answer a slowed visitor gets once over the limit
//   signIn(), account(), uri()   what the line NETRA reads says about a request, without secrets
//
// The gateway asks NETRA; NETRA never connects to a company's network. If NETRA can't be reached the site keeps
// running: the fixes in force stay until their own end time, and no new ones arrive.
// The two fixes below are all it understands. Whatever NETRA sends, it can't read data, change a page or send a
// visitor elsewhere.
import fs from 'fs';
import qs from 'querystring';

const VERSION = '1.0';
const KEY_FILE = '/run/netra/gateway.key'; // when NETRA runs on the same machine (docker-compose.yaml)
const NEVER_FILE = '/etc/nginx/netra/never-touch.conf'; // the list nginx itself goes by (10-settings.sh)
const ACTIONS = ['slow', 'block'];
const LONGEST_S = 24 * 3600; // no fix lasts longer here, whatever NETRA says

const list = (text) => (text || '').split(',').map((s) => s.trim()).filter((s) => s);

// ------------------------------------------------------------------ the two fixes

/** "block:12" -> what is in force for this visitor, and which fix it is. */
function fixFor(r) {
    const fix = ngx.shared.fixes.get(r.variables.remote_addr);
    return fix === undefined ? ['', ''] : fix.split(':');
}

function approved(r) {
    return fixFor(r)[0];
}

/** Counted here and left out of NETRA's log: a stopped attack must not raise the same alarm again. */
function stop(r, status, why) {
    const id = fixFor(r)[1];
    if (id) ngx.shared.stopped.incr(id, 1, 0);
    r.variables.netra_stopped = '1';
    r.headersOut['Content-Type'] = 'text/plain; charset=utf-8';
    r.return(status, `${why}\nIf you think this is a mistake, contact the site${id ? ` and give them this number: ${id}` : ''}.\n`);
}

function blocked(r) {
    stop(r, 403, "This address has been blocked for a while by the site's security team.");
}

function slowed(r) {
    r.headersOut['Retry-After'] = '10';
    stop(r, 429, 'Too many requests from this address. Please wait a few seconds and try again.');
}

// ------------------------------------------------------------------ talking to NETRA

function key() {
    if (process.env.NETRA_KEY) return process.env.NETRA_KEY;
    try {
        return fs.readFileSync(KEY_FILE, 'utf8').trim();
    } catch (e) {
        throw new Error('no key yet: set NETRA_KEY');
    }
}

/** "203.0.113.7 1;" on each line. NETRA is told the same list nginx uses, so it can say no before a person approves. */
function neverTouch() {
    return fs.readFileSync(NEVER_FILE, 'utf8').split('\n').map((line) => line.split(' ')[0]).filter((a) => a);
}

/** Make the gateway's list the approved one. Returns true when something changed. */
function apply(wanted, fixes) {
    let changed = false;
    const keep = {};
    for (const f of wanted) {
        const seconds = Math.min(Number(f.seconds_left), LONGEST_S);
        if (!ACTIONS.includes(f.action) || !(seconds > 0) || typeof f.address !== 'string') continue;
        const value = `${f.action}:${Number(f.id)}`;
        if (fixes.get(f.address) !== value) changed = true;
        fixes.set(f.address, value, Math.ceil(seconds * 1000)); // it ends here by itself, even if NETRA is gone
        keep[f.address] = true;
    }
    for (const address of fixes.keys()) {
        if (!keep[address]) {
            fixes.delete(address);
            changed = true;
        }
    }
    return changed;
}

async function exchange() {
    const { fixes, stopped } = ngx.shared;
    const active = fixes.items().map((i) => Number(i[1].split(':')[1]));
    const counts = {};
    for (const [id, n] of stopped.items()) counts[id] = n;

    const reply = await ngx.fetch(`${process.env.NETRA_URL}/gateway/sync`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${key()}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({
            site: process.env.SITE,
            version: VERSION,
            never_touch: neverTouch(),
            slow_rate: process.env.SLOW_RATE,
            active: active,
            stopped: counts, // totals, not new ones: a report that gets lost or repeated changes nothing
        }),
    });
    if (reply.status !== 200) throw new Error(`it answered ${reply.status}`);
    const answer = await reply.json();
    // Reported, and no longer in force: done with these counts.
    for (const id in counts) if (!active.includes(Number(id))) stopped.delete(id);
    return apply(answer.fixes, fixes);
}

/** Written to the log when it changes, not every two seconds. */
function note(problem) {
    const state = ngx.shared.state;
    const before = state.get('problem');
    if (before === problem) return;
    state.set('problem', problem);
    if (problem) ngx.log(ngx.WARN, `NETRA can't be reached (${problem}). The site keeps running; fixes in force stay until they end.`);
    else ngx.log(ngx.WARN, 'NETRA is connected.');
}

async function sync() {
    if (!process.env.NETRA_URL) return;
    try {
        // Something new is in force (or no longer): tell NETRA now rather than in two seconds.
        if (await exchange()) await exchange();
        note('');
    } catch (e) {
        note(e.message || String(e));
    }
}

function health(r) {
    const problem = ngx.shared.state.get('problem');
    r.headersOut['Content-Type'] = 'application/json';
    r.return(200, JSON.stringify({
        site: process.env.SITE,
        netra: problem === '' ? 'connected' : 'not connected',
        in_force: ngx.shared.fixes.size(),
    }));
}

// ------------------------------------------------------------------ what NETRA reads about a request

/** /Rest/User/Login/ and /rest/user/login are the same page to most sites, so to us too. */
const samePlace = (path) => path.toLowerCase().replace(/\/+$/, '');

function isSignIn(r) {
    if (r.method !== 'POST') return false;
    const here = samePlace(r.variables.uri);
    return list(process.env.SIGN_IN_PATH).some((p) => samePlace(p) === here);
}

/** "ok", "failed", or "" when the request isn't a sign-in. The site's settings say which answers mean it worked. */
function signIn(r) {
    if (!isSignIn(r)) return '';
    return list(process.env.SIGN_IN_OK).includes(String(r.variables.status)) ? 'ok' : 'failed';
}

/** The account name in a sign-in, sent as JSON or as a web form. The password is never looked at. */
function accountIn(body, fields) {
    let sent;
    try {
        sent = JSON.parse(body);
    } catch (e) {
        sent = qs.parse(body);
    }
    for (const f of fields) {
        let v = sent ? sent[f] : undefined;
        if (Array.isArray(v)) v = v[v.length - 1];
        if (typeof v === 'string' && v) return v.slice(0, 200);
    }
    return '-';
}

function account(r) {
    return isSignIn(r) ? accountIn(r.variables.request_body || '', list(process.env.SIGN_IN_ACCOUNT)) : '-';
}

// A reset link or a session in an address would let whoever reads the log in as that person. Only a value that looks
// like a plain token is hidden, so an attack can't hide behind the name "token".
const SECRET = /([?&](?:[a-z_]*token|[a-z_-]*key|password|passwd|pwd|secret|code|session|sid|sig|signature)=)[a-z0-9._~-]{6,}(?=&|$)/gi;
const withoutSecrets = (uri) => uri.replace(SECRET, '$1***');

function uri(r) {
    const u = r.variables.request_uri;
    return u.includes('?') ? withoutSecrets(u) : u;
}

export default { approved, blocked, slowed, sync, health, signIn, account, uri };
