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

    // Run-control dropdown: schedule the watch, run indefinitely, or kill
    const runTrigger = document.getElementById('agRunTrigger');
    const runMenu = document.getElementById('agRunMenu');
    if (runTrigger && runMenu) {
        // Flatpickr works in the viewer's local time; we store UTC. The
        // timezone line makes the conversion explicit so 20:00 in Taipei
        // is never mistaken for 20:00 in New York.
        const fpOpts = { enableTime: true, time_24hr: true,
                         dateFormat: 'Y-m-d H:i', minuteIncrement: 15 };
        const fpStart = window.flatpickr
            ? flatpickr('#agRunStart', fpOpts) : null;
        const fpEnd = window.flatpickr
            ? flatpickr('#agRunEnd', fpOpts) : null;
        const tzEl = document.getElementById('agRunTz');
        if (tzEl) {
            const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
            const off = -new Date().getTimezoneOffset() / 60;
            tzEl.textContent = 'Times in your timezone: ' + tz +
                ' (UTC' + (off >= 0 ? '+' : '') + off + '). Stored universally.';
        }
        const hydrateRunMenu = async () => {
            const rules = await dataFunctions.getRiskSettings();
            if (!rules) return;
            if (fpStart) rules.runStart ? fpStart.setDate(new Date(rules.runStart), false) : fpStart.clear();
            if (fpEnd) rules.runEnd ? fpEnd.setDate(new Date(rules.runEnd), false) : fpEnd.clear();
            const so = document.getElementById('agSessionOnly');
            if (so) so.checked = !!rules.sessionOnly;
            // The schedule, stated plainly — no guessing what's active.
            const cur = document.getElementById('agRunCurrent');
            if (cur) {
                const fmt = (ms) => ms ? new Date(ms).toLocaleString([], {
                    month: 'short', day: 'numeric',
                    hour: '2-digit', minute: '2-digit' }) : 'now';
                const parts = [];
                if (rules.runStart || rules.runEnd) {
                    const ended = rules.runEnd && rules.runEnd < Date.now();
                    parts.push('window ' + fmt(rules.runStart) + ' → ' +
                        (rules.runEnd ? fmt(rules.runEnd) : 'open-ended') +
                        (ended ? ' (ended)' : ''));
                }
                if (rules.sessionOnly) parts.push('US market hours only');
                cur.textContent = parts.length
                    ? 'Scheduled: ' + parts.join(' · ')
                    : 'Running indefinitely — no schedule.';
                cur.classList.toggle('is-indefinite', !parts.length);
            }
        };
        const toggleMenu = () => {
            runMenu.hidden = !runMenu.hidden;
            runTrigger.setAttribute('aria-expanded', String(!runMenu.hidden));
            if (!runMenu.hidden) hydrateRunMenu();
        };
        // Countdown on the chip itself: how long the watch runs — or ∞, or dead
        const remainEl = document.getElementById('agRunRemaining');
        const updateRemaining = async () => {
            if (!remainEl) return;
            const rules = await dataFunctions.getRiskSettings();
            if (!rules) return;
            const dur = (ms) => {
                const m = Math.max(1, Math.round(ms / 60000));
                const h = Math.floor(m / 60);
                return (h ? h + 'h ' : '') + (m % 60) + 'm';
            };
            let txt = '∞';
            if (rules.killSwitch) txt = 'dead';
            else if (rules.runStart && rules.runStart > Date.now()) txt = 'starts in ' + dur(rules.runStart - Date.now());
            else if (rules.runEnd && rules.runEnd > Date.now()) txt = dur(rules.runEnd - Date.now()) + ' left';
            else if (rules.runEnd) txt = 'ended';
            else if (rules.sessionOnly) txt = 'US hours';
            remainEl.textContent = '· ' + txt;
        };
        updateRemaining();
        setInterval(updateRemaining, 60000);
        runMenu.addEventListener('click', () => setTimeout(updateRemaining, 800));

        runTrigger.addEventListener('click', toggleMenu);
        runTrigger.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleMenu(); }
        });
        document.addEventListener('click', (e) => {
            if (!runMenu.hidden && !runMenu.contains(e.target) && !runTrigger.contains(e.target)) {
                runMenu.hidden = true;
                runTrigger.setAttribute('aria-expanded', 'false');
            }
        });
        const saveWindow = async (startDate, endDate) => {
            const result = await dataFunctions.setRunWindow(
                startDate ? startDate.toISOString() : null,
                endDate ? endDate.toISOString() : null);
            if (result.success) { await refreshBeacon(); runMenu.hidden = true; }
            else console.error('run window save failed:', result.error);
        };
        const saveBtn = document.getElementById('agRunSave');
        if (saveBtn) saveBtn.addEventListener('click', () => saveWindow(
            fpStart && fpStart.selectedDates[0],
            fpEnd && fpEnd.selectedDates[0]));
        const foreverBtn = document.getElementById('agRunForever');
        if (foreverBtn) foreverBtn.addEventListener('click', async () => {
            // Indefinite means indefinite: clears the window AND the
            // session gate in one tap.
            await dataFunctions.setSessionOnly(false);
            await saveWindow(null, null);
        });
        // Duration presets: run from right now for N hours
        runMenu.addEventListener('click', (e) => {
            const chip = e.target.closest('.ag-run-chip');
            if (!chip) return;
            const hours = parseInt(chip.dataset.hours, 10);
            saveWindow(new Date(), new Date(Date.now() + hours * 3600000));
        });
        const sessionToggle = document.getElementById('agSessionOnly');
        if (sessionToggle) sessionToggle.addEventListener('change', async () => {
            const result = await dataFunctions.setSessionOnly(sessionToggle.checked);
            if (!result.success) console.error('session-only save failed:', result.error);
            await refreshBeacon();
        });
    }

    // Kill switch in the run menu: engaged = red, bot pauses within a heartbeat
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
