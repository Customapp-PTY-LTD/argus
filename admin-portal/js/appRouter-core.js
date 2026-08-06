/**
 * appRouter-core.js — SINGLE source of truth for the backend connection.
 *
 * Declares the global `_appRouter` object with:
 *   - Backend credential slots (`SupabaseUrl`, `SupabaseAnonKey`, `projectRef`,
 *     `environment`), populated synchronously at script load (no async wait).
 *     THERE IS NO DATABASE YET — every slot is intentionally empty. When one
 *     lands, fill in ENVIRONMENTS below; no other file may ever hardcode a
 *     URL or key.
 *   - Base routing slots (`routeConfig`, `currentRoute`, `basePath`, …) that
 *     appRouter.js fills in.
 *
 * Follows the FruitLive admin-portal convention (appRouter-core.js +
 * appRouter.js + appRouteConfig.json + data-functions.js).
 */
var _appRouter = (function () {
    const ENVIRONMENTS = {
        // dev and demo ALWAYS look at the demo-account project. Anon key is
        // public by design (RLS enforces access).
        dev: {
            projectRef: 'wyiapfxzzyzzacbqxiwq',
            url: 'https://wyiapfxzzyzzacbqxiwq.supabase.co',
            anonKey: 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Ind5aWFwZnh6enl6emFjYnF4aXdxIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODU5ODMxOTksImV4cCI6MjEwMTU1OTE5OX0.tw8yiCKssbMEKAhi7JwyOscN5EaSk-btz3JgDu4n_gY'
        },
        demo: {
            projectRef: 'wyiapfxzzyzzacbqxiwq',
            url: 'https://wyiapfxzzyzzacbqxiwq.supabase.co',
            anonKey: 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Ind5aWFwZnh6enl6emFjYnF4aXdxIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODU5ODMxOTksImV4cCI6MjEwMTU1OTE5OX0.tw8yiCKssbMEKAhi7JwyOscN5EaSk-btz3JgDu4n_gY'
        },
        // The money era. Deliberately empty until the Stage 7 go-live gate
        // passes — an unprovisioned prod cannot look at anything.
        prod: {
            projectRef: '',
            url: '',
            anonKey: ''
        }
    };

    function detectEnvironment() {
        if (typeof location === 'undefined') return 'dev';
        try {
            const params = typeof URLSearchParams !== 'undefined'
                ? new URLSearchParams(location.search) : null;
            const override = (params && params.get('env'))
                || (typeof localStorage !== 'undefined' && localStorage.getItem('argus_env'));
            if (override && ENVIRONMENTS[override]) return override;
        } catch (e) { /* ignore */ }
        return 'dev';
    }

    const ACTIVE_ENV_NAME = detectEnvironment();
    const ACTIVE_ENV = ENVIRONMENTS[ACTIVE_ENV_NAME] || ENVIRONMENTS.dev;

    return {
        version: '0.1.0',
        // Cache-bust helper used by the module loader.
        addVersionToUrl: function (url) {
            const version = (typeof window !== 'undefined' && window.APP_VERSION) || Date.now();
            const separator = url.indexOf('?') >= 0 ? '&' : '?';
            return url + separator + 'v=' + version;
        },
        // ── Credentials (single source of truth; empty until a DB exists) ──
        environment: ACTIVE_ENV_NAME,
        projectRef: ACTIVE_ENV.projectRef,
        SupabaseUrl: ACTIVE_ENV.url,
        SupabaseAnonKey: ACTIVE_ENV.anonKey,
        getEnvironment: function () { return ACTIVE_ENV_NAME; },
        hasBackend: function () { return !!ACTIVE_ENV.url; },
        // ── Routing slots (filled by appRouter.js) ─────────────────────────
        routeConfigPath: '',
        basePath: '',
        defaultRoute: '',
        contentContainer: '',
        routeConfig: null,
        currentRoute: null,
        // ── Misc state ─────────────────────────────────────────────────────
        breadCrumbs: [],
        routeParams: {},
        moduleInitTimer: null,
        loadGeneration: 0,
        env: null
    };
})();
