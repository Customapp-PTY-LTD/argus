/**
 * Supabase client singleton — reads credentials ONLY from _appRouter
 * (appRouter-core.js), never hardcodes them. FruitLive convention.
 */
(function () {
    let client = null;

    window.getSupabaseClient = function () {
        if (client) return client;
        if (typeof supabase === 'undefined') {
            console.warn('supabase-js not loaded');
            return null;
        }
        if (typeof _appRouter === 'undefined' || !_appRouter.hasBackend()) {
            return null;
        }
        client = supabase.createClient(_appRouter.SupabaseUrl, _appRouter.SupabaseAnonKey);
        return client;
    };
})();
