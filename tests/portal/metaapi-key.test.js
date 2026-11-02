// The Settings page's MetaApi key field: the offline checks, the connection
// test, and the data-layer calls that file the key. The key is a secret, so
// these pin what must NEVER happen as much as what must:
//   - a key that fails the offline checks is never sent anywhere;
//   - the account id cannot inject into the request path;
//   - no result message ever contains the key;
//   - filing a key reads nothing back, and the log read never asks for `*`.
// Run: node --test tests/portal/
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.join(__dirname, '..', '..', 'admin-portal', 'js');
const metaApiKey = require(path.join(root, 'metaapi-key.js'));

const NOW = Date.parse('2026-11-02T12:00:00Z');
const DAY = 86400000;
const ACCOUNT = 'ee003d70-1111-2222-3333-444455556666';

function b64url(obj) {
    return Buffer.from(JSON.stringify(obj)).toString('base64url');
}
function makeKey(daysFromNow, salt = 'a') {
    const exp = Math.floor((NOW + daysFromNow * DAY) / 1000);
    return b64url({ alg: 'RS512' }) + '.' + b64url({ exp, s: salt }) + '.sig' + salt;
}

function stubFetch(status, body, calls) {
    return async (url, init) => {
        calls.push({ url, init });
        return { status, ok: status >= 200 && status < 300, json: async () => body };
    };
}

test('offline checks: good key, junk, wrong shape, expired', () => {
    const good = metaApiKey.check(makeKey(60), NOW);
    assert.equal(good.ok, true);
    assert.equal(good.daysLeft, 60);
    for (const junk of ['', '   ', null, undefined, 'nope', 'a b.c.d', 'x'.repeat(9000) + '.b.c', 'aaa.e30.ccc']) {
        assert.equal(metaApiKey.check(junk, NOW).ok, false, String(junk).slice(0, 20));
    }
    const old = metaApiKey.check(makeKey(-2), NOW);
    assert.equal(old.ok, false);
    assert.match(old.message, /expired on 2026-10-31/);
});

function makeUnlimitedKey(salt = 'a') {
    return b64url({ alg: 'RS512' }) + '.' + b64url({ _id: 'k1', tokenId: salt }) + '.sig' + salt;
}

test('an unlimited key (no exp claim) passes the offline checks as never expiring', () => {
    const r = metaApiKey.check(makeUnlimitedKey(), NOW);
    assert.equal(r.ok, true);
    assert.equal(r.never, true);
    assert.equal(r.expiresAt, null);
    assert.equal(r.daysLeft, null);
    assert.equal(metaApiKey.neverExpires(makeUnlimitedKey()), true);
});

test('neverExpires vouches only for a readable payload with content and no exp', () => {
    const list = Buffer.from('[1]').toString('base64url');
    for (const tok of [makeKey(30), 'aaa.e30.ccc', 'aaa.AAAA.ccc', 'aaa.' + list + '.ccc', '', null, undefined]) {
        assert.equal(metaApiKey.neverExpires(tok), false, String(tok).slice(0, 24));
    }
    // an empty payload and a non-JSON payload stay refused by the offline check
    assert.equal(metaApiKey.check('aaa.e30.ccc', NOW).ok, false);
    assert.equal(metaApiKey.check('aaa.AAAA.ccc', NOW).ok, false);
});

test('testing an unlimited key reaches MetaApi and reports it as never expiring', async () => {
    const calls = [];
    const key = makeUnlimitedKey('u');
    const r = await metaApiKey.test(key, ACCOUNT, {
        fetch: stubFetch(200, { name: 'demo', login: '123', server: 'Exness-MT5Trial14', state: 'DEPLOYED' }, calls),
        now: NOW
    });
    assert.equal(r.ok, true);
    assert.equal(r.never, true);
    assert.equal(r.expiresAt, null);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].init.headers['auth-token'], key);
    assert.ok(!JSON.stringify(r).includes(key), 'the result must never contain the key');
});

test('a key that fails the offline checks never reaches fetch', async () => {
    for (const bad of ['', 'nope', makeKey(-5)]) {
        const calls = [];
        const r = await metaApiKey.test(bad, ACCOUNT, { fetch: stubFetch(200, {}, calls), now: NOW });
        assert.equal(r.ok, false);
        assert.equal(r.stage, 'key');
        assert.equal(calls.length, 0, 'a bad key must not be sent to MetaApi');
    }
});

test('the account id is allowlisted before it goes into the URL', async () => {
    for (const bad of [null, '', 'short', '../../users/x', 'abc/def/ghi/jkl', 'a b c d e f g h', ACCOUNT + '?x=1']) {
        const calls = [];
        const r = await metaApiKey.test(makeKey(60), bad, { fetch: stubFetch(200, {}, calls), now: NOW });
        assert.equal(r.ok, false, String(bad));
        assert.equal(r.stage, 'account');
        // The bad id never reaches a URL. The only request is the fixed
        // "which accounts can this key see" list, so the right one can be picked.
        for (const c of calls) {
            assert.ok(c.url.endsWith('/users/current/accounts?limit=50'), c.url);
            assert.equal(c.url.includes('users/x'), false);
        }
    }
});

test('with no account id, the key lists its accounts so one can be picked', async () => {
    const calls = [];
    const r = await metaApiKey.test(makeKey(60), '', {
        fetch: stubFetch(200, [{ _id: 'aaaa1111-2222-3333-4444-555566667777', name: 'argus demo',
                                 login: 416323833, server: 'Exness-MT5Trial14', state: 'DEPLOYED' }], calls),
        now: NOW
    });
    assert.equal(r.ok, false);
    assert.equal(r.stage, 'account');
    assert.equal(r.visible.length, 1);
    assert.equal(r.visible[0].id, 'aaaa1111-2222-3333-4444-555566667777');
    assert.match(r.message, /Which account should this key trade on/);
    assert.equal(calls.length, 1);
});

test('with no account id and nothing listable, it says to paste the id', async () => {
    const r = await metaApiKey.test(makeKey(60), null, {
        fetch: async () => { throw new TypeError('Failed to fetch'); }, now: NOW
    });
    assert.equal(r.stage, 'account');
    assert.equal(r.visible, null);
    assert.match(r.message, /Paste the MetaApi account id first/);
});

test('a passing key is sent once, only as the auth-token header, to MetaApi', async () => {
    const key = makeKey(60);
    const calls = [];
    const r = await metaApiKey.test(key, ACCOUNT, {
        fetch: stubFetch(200, { name: 'Exness demo', login: '123', server: 'Exness-MT5Trial', state: 'DEPLOYED', connectionStatus: 'CONNECTED' }, calls),
        now: NOW
    });
    assert.equal(r.ok, true);
    assert.equal(r.daysLeft, 60);
    assert.deepEqual(r.account, { name: 'Exness demo', login: '123', server: 'Exness-MT5Trial', state: 'DEPLOYED', connectionStatus: 'CONNECTED' });
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, 'https://mt-provisioning-api-v1.agiliumtrade.agiliumtrade.ai/users/current/accounts/' + ACCOUNT);
    assert.deepEqual(calls[0].init.headers, { 'auth-token': key });
    assert.equal(calls[0].url.includes(key), false, 'the key must not be in the URL');
});

test('each MetaApi answer maps to a clear stage', async () => {
    const cases = [
        [401, { message: 'Failed to authorize user (abc)' }, 'rejected'],
        [403, { message: 'top up your account' }, 'forbidden'],
        [404, { message: 'not found' }, 'not-found'],
        [500, { message: 'boom' }, 'http'],
    ];
    for (const [status, body, stage] of cases) {
        const r = await metaApiKey.test(makeKey(60), ACCOUNT, { fetch: stubFetch(status, body, []), now: NOW });
        assert.equal(r.ok, false, String(status));
        assert.equal(r.stage, stage, String(status));
    }
});

// A fetch that answers each call in turn: [[status, body], ...].
function stubSequence(answers, calls) {
    let i = 0;
    return async (url, init) => {
        calls.push({ url, init });
        const [status, body] = answers[Math.min(i++, answers.length - 1)];
        return { status, ok: status >= 200 && status < 300, json: async () => body };
    };
}

test('a 404 asks what the key CAN see and names those accounts with their ids', async () => {
    const calls = [];
    const key = makeKey(60, 'LISTSALT');
    const r = await metaApiKey.test(key, ACCOUNT, {
        fetch: stubSequence([[404, { message: 'not found' }], [200, [
            { _id: 'aaaa1111-2222-3333-4444-555566667777', name: 'argus demo', login: 416323833,
              server: 'Exness-MT5Trial14', state: 'DEPLOYED' },
            { _id: 'bbbb1111-2222-3333-4444-555566667777', name: 'old', login: '414117435',
              server: 'Exness-MT5Trial6', state: 'UNDEPLOYED' }
        ]]], calls),
        now: NOW
    });
    assert.equal(r.ok, false);
    assert.equal(r.stage, 'not-found');
    assert.equal(calls.length, 2);
    assert.ok(calls[1].url.endsWith('/users/current/accounts?limit=50'), calls[1].url);
    assert.deepEqual(calls[1].init.headers, { 'auth-token': key });
    assert.equal(calls[1].url.includes(key), false, 'the key must not be in the URL');
    assert.match(r.message, /cannot see the bot's MetaApi account \(ee003d70/);
    assert.match(r.message, /argus demo \| 416323833 @ Exness-MT5Trial14 \| DEPLOYED {2}\(id aaaa1111-2222-3333-4444-555566667777\)/);
    assert.match(r.message, /414117435 @ Exness-MT5Trial6/);
    assert.equal(r.visible.length, 2);
    assert.equal(JSON.stringify(r).includes('LISTSALT'), false, 'the key must never appear in the result');
});

test('the list may come back wrapped as {items: [...]}, and is capped at 10', async () => {
    const many = Array.from({ length: 15 }, (_, n) => ({ _id: 'id-' + n, name: 'acc' + n }));
    const r = await metaApiKey.test(makeKey(60), ACCOUNT, {
        fetch: stubSequence([[404, {}], [200, { items: many, count: 15 }]], []), now: NOW
    });
    assert.equal(r.visible.length, 10);
});

test('a failing or non-list answer keeps the plain 404 message', async () => {
    for (const second of [[500, {}], [200, { unexpected: true }], [200, 'text']]) {
        const r = await metaApiKey.test(makeKey(60), ACCOUNT, {
            fetch: stubSequence([[404, {}], second], []), now: NOW
        });
        assert.equal(r.stage, 'not-found');
        assert.equal(r.visible, null);
        assert.match(r.message, /different MetaApi profile/);
    }
    const down = await metaApiKey.test(makeKey(60), ACCOUNT, {
        fetch: async (url) => {
            if (url.endsWith('/accounts?limit=50')) throw new TypeError('Failed to fetch');
            return { status: 404, ok: false, json: async () => ({}) };
        }, now: NOW
    });
    assert.equal(down.visible, null);
    assert.match(down.message, /different MetaApi profile/);
});

test('an empty list says the key belongs to a profile with no accounts', async () => {
    const r = await metaApiKey.test(makeKey(60), ACCOUNT, {
        fetch: stubSequence([[404, {}], [200, []]], []), now: NOW
    });
    assert.deepEqual(r.visible, []);
    assert.match(r.message, /no accounts at all/);
});

test('hostile account fields are cut down to short plain strings', async () => {
    const r = await metaApiKey.test(makeKey(60), ACCOUNT, {
        fetch: stubSequence([[404, {}], [200, [
            { _id: { evil: true }, name: '<img src=x onerror=alert(1)>'.repeat(10), login: ['x'], server: null }
        ]]], []), now: NOW
    });
    const a = r.visible[0];
    assert.equal(a.id, '');
    assert.equal(a.login, '');
    assert.equal(a.server, '');
    assert.ok(a.name.length <= 60);
});

test('a network or CORS failure says the key was NOT tested', async () => {
    const r = await metaApiKey.test(makeKey(60), ACCOUNT, {
        fetch: async () => { throw new TypeError('Failed to fetch'); }, now: NOW
    });
    assert.equal(r.ok, false);
    assert.equal(r.stage, 'network');
    assert.match(r.message, /not tested/);
});

test('no result message ever contains the key', async () => {
    const key = makeKey(60, 'SECRETSALT');
    const outcomes = [
        await metaApiKey.test(key, ACCOUNT, { fetch: stubFetch(401, { message: 'bad' }, []), now: NOW }),
        await metaApiKey.test(key, ACCOUNT, { fetch: stubFetch(403, { message: 'no' }, []), now: NOW }),
        await metaApiKey.test(key, ACCOUNT, { fetch: stubFetch(404, {}, []), now: NOW }),
        await metaApiKey.test(key, ACCOUNT, { fetch: stubFetch(500, {}, []), now: NOW }),
        await metaApiKey.test(key, ACCOUNT, { fetch: async () => { throw new Error('socket ' + key); }, now: NOW }),
        await metaApiKey.test(key, null, { fetch: stubFetch(200, {}, []), now: NOW }),
        await metaApiKey.test(key, ACCOUNT, { fetch: stubFetch(200, { name: 'x' }, []), now: NOW }),
    ];
    for (const o of outcomes) {
        assert.equal(JSON.stringify(o).includes('SECRETSALT'), false, JSON.stringify(o));
        assert.equal(JSON.stringify(o).includes(key), false);
    }
});

// ── the data layer ──────────────────────────────────────────────────────
function loadDataFunctions(log, { insertError = null, selectError = null, keyStub = null } = {}) {
    const client = {
        from(table) {
            const call = { table, ops: [] };
            log.push(call);
            const chain = {
                insert: (row) => { call.ops.push(['insert', row]); return Promise.resolve({ error: insertError }); },
                select: (cols) => { call.ops.push(['select', cols]); return chain; },
                eq: () => chain, order: () => chain, limit: () => chain,
                maybeSingle: () => Promise.resolve({ data: null, error: null }),
                then(resolve) { resolve({ data: [{ id: 3, status: 'applied' }], error: selectError }); },
            };
            return chain;
        },
    };
    const sandbox = {
        window: { getSupabaseClient: () => client },
        _appRouter: { hasBackend: () => true },
        randPerPoint: require(path.join(root, 'rand-per-point.js')),
        metaApiKey: keyStub || metaApiKey, console, Date, Number, Object, Math, Promise,
    };
    vm.createContext(sandbox);
    vm.runInContext(fs.readFileSync(path.join(root, 'data-functions.js'), 'utf8')
        + '\nthis.dataFunctions = dataFunctions;', sandbox);
    return sandbox.dataFunctions;
}

test('filing a key inserts only provider and token, and reads nothing back', async () => {
    const log = [];
    const df = loadDataFunctions(log);
    const key = makeKey(60);
    const res = await df.submitMetaApiKey('  ' + key + '  ');
    assert.equal(res.success, true);
    assert.equal(log.length, 1);
    assert.equal(log[0].table, 'credential_submissions');
    // JSON round-trip: objects built inside the vm sandbox are another realm's.
    assert.deepEqual(JSON.parse(JSON.stringify(log[0].ops)), [['insert', { provider: 'metaapi', token: key }]]);
});

test('a key filed with an account id inserts the pair, trimmed, and nothing else', async () => {
    const log = [];
    const df = loadDataFunctions(log);
    const key = makeKey(60);
    const res = await df.submitMetaApiKey(key, '  ' + ACCOUNT + '  ');
    assert.equal(res.success, true);
    assert.deepEqual(JSON.parse(JSON.stringify(log[0].ops)),
        [['insert', { provider: 'metaapi', token: key, account_id: ACCOUNT }]]);
});

test('a blank account id files the key alone (the bot keeps the account in use)', async () => {
    const log = [];
    const df = loadDataFunctions(log);
    const key = makeKey(60);
    for (const blank of ['', '   ', undefined, null]) {
        log.length = 0;
        const res = await df.submitMetaApiKey(key, blank);
        assert.equal(res.success, true);
        assert.deepEqual(JSON.parse(JSON.stringify(log[0].ops)),
            [['insert', { provider: 'metaapi', token: key }]], String(blank));
    }
});

test('a malformed account id is refused before anything reaches the database', async () => {
    for (const bad of ['short', '../../users/x', 'abc/def/ghi/jkl', 'a b c d e f g h', ACCOUNT + '?x=1', 'x'.repeat(65)]) {
        const log = [];
        const df = loadDataFunctions(log);
        const res = await df.submitMetaApiKey(makeKey(60), bad);
        assert.equal(res.success, false, bad);
        assert.match(res.error, /account id/);
        assert.equal(log.length, 0, 'nothing may reach the database for ' + bad);
    }
});

test('testing passes the pasted account id through, and the bot\'s own when blank', async () => {
    const seen = [];
    const stub = { check: metaApiKey.check, ACCOUNT_ID: metaApiKey.ACCOUNT_ID,
                   test: async (token, id) => { seen.push(id); return { ok: true }; } };
    const log = [];
    const df = loadDataFunctions(log, { keyStub: stub });
    await df.testMetaApiKey(makeKey(60), ACCOUNT);
    assert.deepEqual(seen, [ACCOUNT]);
    assert.equal(log.length, 0, 'a pasted account needs no read of the bot status');
    await df.testMetaApiKey(makeKey(60), '');
    assert.equal(log.length, 1, 'a blank one falls back to the bot status');
    assert.equal(log[0].table, 'bot_status');
});

test('the submission log reads the account id column, and still never the token', async () => {
    const log = [];
    const df = loadDataFunctions(log);
    await df.getKeySubmissions({ limit: 5 });
    const cols = log[0].ops.find(o => o[0] === 'select')[1];
    assert.match(cols, /\baccount_id\b/);
    assert.equal(/\btoken\b(?!_)/.test(cols), false, cols);
});

test('a key that fails the offline check is not filed at all', async () => {
    const log = [];
    const df = loadDataFunctions(log);
    const res = await df.submitMetaApiKey(makeKey(-1));
    assert.equal(res.success, false);
    assert.equal(log.length, 0, 'nothing may reach the database');
});

test('a failed insert reports the database message, never the key', async () => {
    const log = [];
    const df = loadDataFunctions(log, { insertError: { message: 'permission denied for table credential_submissions' } });
    const key = makeKey(60, 'LEAKCHECK');
    const res = await df.submitMetaApiKey(key);
    assert.equal(res.success, false);
    assert.equal(JSON.stringify(res).includes('LEAKCHECK'), false);
});

test('the submission log names its columns - never select(*), never the token', async () => {
    const log = [];
    const df = loadDataFunctions(log);
    const { rows, unavailable } = await df.getKeySubmissions({ limit: 5 });
    assert.equal(unavailable, false);
    assert.equal(rows.length, 1);
    const cols = log[0].ops.find(o => o[0] === 'select')[1];
    assert.notEqual(cols.trim(), '*');
    assert.equal(/\btoken\b(?!_)/.test(cols), false, cols);
});

test('a missing table reads as unavailable, not as a crash', async () => {
    const df = loadDataFunctions([], { selectError: { message: 'relation does not exist' } });
    const r = await df.getKeySubmissions();
    assert.equal(r.unavailable, true);
    assert.equal(r.rows.length, 0);
});
