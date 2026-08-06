/**
 * Shell bootstrap: starts the router and keeps the chrome (topbar clock,
 * mock-data badge, sidebar eye) in sync with dataFunctions.
 */
$(document).ready(async function () {
    ThemeManager.init();
    dataFunctions.init();

    // Authoritative auth gate (pre-paint script already caught the obvious
    // case): no live session → signin. Also react to sign-outs elsewhere.
    const sb = dataFunctions.getSupabase();
    if (sb) {
        const { data: { session } } = await sb.auth.getSession();
        if (!session) {
            window.location.replace('signin.html');
            return;
        }
        sb.auth.onAuthStateChange((event) => {
            if (event === 'SIGNED_OUT') window.location.replace('signin.html');
        });
    }
    const signOutBtn = document.getElementById('agSignOut');
    if (signOutBtn && sb) {
        signOutBtn.addEventListener('click', async () => {
            await sb.auth.signOut();
        });
    }

    // Mock-data badge: visible until a real backend is connected.
    if (!dataFunctions.isLive()) {
        const badge = document.getElementById('agMockBadge');
        if (badge) badge.hidden = false;
    }

    // Topbar clock (the watchman never sleeps)
    const clockEl = document.getElementById('agClock');
    if (clockEl) {
        const tick = () => {
            clockEl.textContent = new Date().toLocaleTimeString('en-GB');
        };
        tick();
        setInterval(tick, 1000);
    }

    // Frieze beacon <- bot state (refreshed on every data refresh)
    const refreshBeacon = async () => {
        try {
            const status = await dataFunctions.getBotStatus();
            const stateEl = document.getElementById('agBotState');
            if (stateEl) stateEl.textContent = status.state;
            const beacon = document.querySelector('.ag-frieze-beacon');
            if (beacon) beacon.classList.toggle('is-running', status.state === 'running');
        } catch (e) {
            console.warn('bot status unavailable', e);
        }
    };
    await refreshBeacon();

    // Kill switch in the frieze: engaged = red, bot pauses within a heartbeat
    const killBtn = document.getElementById('agKillSwitch');
    const refreshKillSwitch = async () => {
        if (!killBtn) return;
        const rules = await dataFunctions.getRiskSettings();
        if (!rules) return;
        killBtn.classList.toggle('engaged', !!rules.killSwitch);
        killBtn.querySelector('span').textContent = rules.killSwitch ? 'killed — resume' : 'kill';
    };
    if (killBtn) {
        killBtn.addEventListener('click', async () => {
            const engaged = killBtn.classList.contains('engaged');
            const result = await dataFunctions.setKillSwitch(!engaged);
            if (result.success) {
                await refreshKillSwitch();
                await refreshBeacon();
            } else {
                console.error('kill switch save failed:', result.error);
            }
        });
        await refreshKillSwitch();
    }

    await _appRouter.init();

    // Click-to-reveal help: any ⓘ toggles its field's explanation panel
    document.addEventListener('click', (e) => {
        const icon = e.target.closest('.ag-help');
        if (!icon) return;
        const field = icon.closest('.ag-field');
        const panel = field && field.querySelector('.ag-field-help');
        if (panel) panel.hidden = !panel.hidden;
    });

    // ── Data refresh: every 30s while the tab is visible, plus the topbar
    // button. The runner writes new numbers every cycle; this reads them.
    // Auto-refresh skips Risk & Settings so it never clobbers form edits.
    const refreshData = async (manual) => {
        const route = _appRouter.currentRoute;
        if (!route) return;
        if (!manual && route === 'settings') return;
        await refreshBeacon();
        await refreshKillSwitch();
        _appRouter.initializeModule(route);
    };

    setInterval(() => {
        if (!document.hidden) refreshData(false);
    }, 30000);

    const refreshBtn = document.getElementById('agRefreshBtn');
    if (refreshBtn) {
        refreshBtn.addEventListener('click', async () => {
            refreshBtn.classList.add('is-refreshing');
            try {
                await refreshData(true);
            } finally {
                setTimeout(() => refreshBtn.classList.remove('is-refreshing'), 600);
            }
        });
    }
});
