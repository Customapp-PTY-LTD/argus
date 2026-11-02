/**
 * MetaApi key: the checks and the connection test behind the Settings page's
 * "paste a new key" field.
 *
 * The test runs in the BROWSER, straight against MetaApi's provisioning API
 * (it answers `access-control-allow-origin: *`), so it works even when the bot
 * is down - which is when an expired key needs replacing - and a key that
 * fails is never filed or stored anywhere. Only a key that passes can be saved.
 *
 * The key is a secret: nothing here logs it, puts it in a URL, or stores it.
 * It travels only in the `auth-token` header to MetaApi, and later (on Save)
 * into the insert-only credential_submissions table.
 *
 * Plain script: a browser global (`metaApiKey`), and require()-able from node
 * for tests/portal/metaapi-key.test.js.
 */
(function (root, factory) {
    if (typeof module === 'object' && module.exports) module.exports = factory();
    else root.metaApiKey = factory();
})(typeof self !== 'undefined' ? self : this, function () {

    const API = 'https://mt-provisioning-api-v1.agiliumtrade.agiliumtrade.ai';
    // Three dot-separated base64url parts - a JWT. Checked before ANY request.
    const JWT_SHAPE = /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
    // Allowlist for the account id that goes into the request path.
    const ACCOUNT_ID = /^[A-Za-z0-9-]{8,64}$/;
    const MAX_LEN = 8192;
    const TIMEOUT_MS = 15000;
    const DAY_MS = 86400000;

    /** Expiry (ms since epoch) read off the JWT, or null. The signature is
     *  not checked here - only MetaApi can do that, which is the test. */
    function expiryMs(token) {
        try {
            const part = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
            const padded = part + '='.repeat((4 - (part.length % 4)) % 4);
            const exp = JSON.parse(atob(padded)).exp;
            return typeof exp === 'number' && isFinite(exp) ? exp * 1000 : null;
        } catch (e) {
            return null;
        }
    }

    /** True for an "unlimited" key: a readable payload with real content and
     *  no `exp` claim. False for anything unreadable or empty (not trusted)
     *  and for any key that carries an expiry. */
    function neverExpires(token) {
        try {
            const part = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
            const padded = part + '='.repeat((4 - (part.length % 4)) % 4);
            const claims = JSON.parse(atob(padded));
            return !!claims && typeof claims === 'object' && !Array.isArray(claims)
                && Object.keys(claims).length > 0 && !('exp' in claims);
        } catch (e) {
            return false;
        }
    }

    /** Offline checks: shape and expiry. {ok, message}, or {ok, expiresAt,
     *  daysLeft}, or for an unlimited key {ok, never: true, expiresAt: null,
     *  daysLeft: null}. */
    function check(token, now) {
        const t = typeof token === 'string' ? token.trim() : '';
        if (!t) return { ok: false, message: 'Paste the key first.' };
        if (t.length > MAX_LEN || !JWT_SHAPE.test(t)) {
            return { ok: false, message: 'That does not look like a MetaApi key (expected three parts separated by dots).' };
        }
        const exp = expiryMs(t);
        if (exp === null) {
            if (neverExpires(t)) return { ok: true, never: true, expiresAt: null, daysLeft: null };
            return { ok: false, message: 'No expiry date could be read from this key.' };
        }
        const at = typeof now === 'number' ? now : Date.now();
        if (exp <= at) {
            return { ok: false, message: 'This key expired on ' + new Date(exp).toISOString().slice(0, 10) + '.' };
        }
        return { ok: true, expiresAt: exp, daysLeft: Math.floor((exp - at) / DAY_MS) };
    }

    function brief(text) {
        return String(text || '').replace(/\s+/g, ' ').trim().slice(0, 200);
    }

    /**
     * Ask MetaApi whether this key can see the bot's account.
     * opts: { fetch, now } for tests. Never throws.
     * Resolves {ok:true, expiresAt, daysLeft, account:{...}} or
     * {ok:false, stage:'key'|'account'|'network'|'rejected'|'forbidden'|'not-found'|'http', message}.
     */
    async function test(token, accountId, opts) {
        const o = opts || {};
        const t = typeof token === 'string' ? token.trim() : '';
        const offline = check(t, o.now);
        if (!offline.ok) return { ok: false, stage: 'key', message: offline.message };
        if (!ACCOUNT_ID.test(accountId || '')) {
            return { ok: false, stage: 'account',
                     message: 'The bot has not reported its MetaApi account yet, so there is nothing to test against. It does this when it starts.' };
        }
        const doFetch = o.fetch || (typeof fetch === 'function' ? fetch : null);
        if (!doFetch) return { ok: false, stage: 'network', message: 'This browser cannot make the request.' };

        const controller = typeof AbortController === 'function' ? new AbortController() : null;
        const timer = controller ? setTimeout(function () { controller.abort(); }, TIMEOUT_MS) : null;
        let resp;
        try {
            resp = await doFetch(API + '/users/current/accounts/' + encodeURIComponent(accountId), {
                headers: { 'auth-token': t },
                signal: controller ? controller.signal : undefined
            });
        } catch (e) {
            return { ok: false, stage: 'network',
                     message: 'Could not reach MetaApi from this browser (network, timeout or CORS). The key was not tested.' };
        } finally {
            if (timer) clearTimeout(timer);
        }

        let body = null;
        try { body = await resp.json(); } catch (e) { /* not JSON */ }
        const said = brief(body && body.message);

        if (resp.status === 401) {
            return { ok: false, stage: 'rejected', message: 'MetaApi rejected this key. ' + said };
        }
        if (resp.status === 403) {
            return { ok: false, stage: 'forbidden',
                     message: 'MetaApi refused the request (403) - the key is real but not allowed this. Credits or permissions? ' + said };
        }
        if (resp.status === 404) {
            return { ok: false, stage: 'not-found',
                     message: 'The key works but cannot see the bot\'s MetaApi account. It was probably created under a different MetaApi profile.' };
        }
        if (!resp.ok) {
            return { ok: false, stage: 'http', message: 'MetaApi answered HTTP ' + resp.status + '. ' + said };
        }
        const a = body || {};
        return {
            ok: true,
            never: !!offline.never,
            expiresAt: offline.expiresAt,
            daysLeft: offline.daysLeft,
            account: {
                name: a.name || null,
                login: a.login || null,
                server: a.server || null,
                state: a.state || null,
                connectionStatus: a.connectionStatus || null
            }
        };
    }

    return { check: check, test: test, expiryMs: expiryMs, neverExpires: neverExpires, ACCOUNT_ID: ACCOUNT_ID };
});
