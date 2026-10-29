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

// ── Record explainer: the trade's whole story in an offcanvas ──
// (global: other tables — decisions feed, signals — resolve into it too)
window.agOpenTradeRecord = openTradeRecord;

// Resolve a table row's context (instrument + moment) to the trade whose
// lifetime contains it, then open the record.
window.agOpenTradeForContext = async function (instrument, atMs) {
    const trades = await dataFunctions.getTrades({ limit: 200 });
    const hit = trades.find(t => t.instrument === instrument &&
        t.openedAt - 120e3 <= atMs &&
        atMs <= (t.closedAt || Date.now()) + 120e3);
    if (hit) openTradeRecord(hit);
    return !!hit;
};

async function openTradeRecord(t) {
    if (!t) return;
    const esc = dataFunctions.escapeHtml;
    const [decisions, playbook] = await Promise.all([
        dataFunctions.getRecentDecisions({ limit: 150 }),
        dataFunctions.getPlaybook()
    ]);
    const windowStart = t.openedAt - 3600e3;
    const windowEnd = (t.closedAt || Date.now()) + 3600e3;
    const trail = decisions.filter(d => d.instrument === t.instrument &&
        d.at >= windowStart && d.at <= windowEnd);
    const page = t.setupKey ? playbook.find(p => p.setupKey === t.setupKey) : null;

    const won = t.pnl > 0;
    let verdict;
    if (!t.closedAt) verdict = 'Still open — being managed live.';
    else if (t.closeReason) verdict = 'Closed by a human: ' + t.closeReason + '.';
    else if (won) verdict = 'Closed ' + dataFunctions.formatSignedMoney(t.pnl, t.currency) +
        ' — the discipline banked it.';
    else {
        const slPct = t.sl && t.entry ? Math.abs(t.sl - t.entry) / t.entry * 100 : null;
        const lossPct = t.exit && t.entry ? Math.abs(t.exit - t.entry) / t.entry * 100 : null;
        verdict = 'A loss — ' + dataFunctions.formatSignedMoney(t.pnl, t.currency) +
            (slPct && lossPct && lossPct < slPct * 0.9
                ? '. Cut at ' + lossPct.toFixed(2) + '% — under the ' + slPct.toFixed(2) +
                  '% stop, so the exit rules took the smaller loss rather than riding to the stop.'
                : '. The stop did its job: worst case was capped before the trade was ever opened.');
    }

    let oc = document.getElementById('agTradeOffcanvas');
    if (!oc) {
        oc = document.createElement('div');
        oc.id = 'agTradeOffcanvas';
        oc.className = 'ag-offcanvas';
        document.body.appendChild(oc);
        const backdrop = document.createElement('div');
        backdrop.id = 'agOffcanvasBackdrop';
        backdrop.className = 'ag-offcanvas-backdrop';
        backdrop.addEventListener('click', () => document.body.classList.remove('ag-offcanvas-open'));
        document.body.appendChild(backdrop);
    }
    oc.innerHTML = `
        <div class="ag-offcanvas-head">
            <strong>${esc(t.instrument)} ${esc(t.side)}</strong>
            <span class="${won ? 'ag-pos' : 'ag-neg'}">${esc(dataFunctions.formatSignedMoney(t.pnl, t.currency))}</span>
            <button type="button" class="ag-offcanvas-close" aria-label="Close panel">&times;</button>
        </div>
        <p class="ag-ask-verdict">${esc(verdict)}</p>
        <p class="ag-oc-label">Why it was opened</p>
        <p class="ag-oc-reason">${esc(t.reason || '—')}</p>
        <div class="ag-oc-chart" id="agOcRecordChart"></div>
        <p class="ag-oc-label">The numbers</p>
        <p class="ag-oc-meta">${esc(dataFunctions.formatRandPerPoint(t.randPerPoint, t.currency))} @ ${t.entry}${t.exit ? ' → ' + t.exit : ''}
            · held ${t.holdHours ? (t.holdHours < 1 ? Math.round(t.holdHours * 60) + 'm' : t.holdHours.toFixed(1) + 'h') : '—'}
            · peaked ${(t.peakPct >= 0 ? '+' : '')}${t.peakPct.toFixed(2)}%
            ${t.sl ? '· stop ' + t.sl : ''} ${t.tp ? '· target ' + t.tp : ''}</p>
        ${page ? `<p class="ag-oc-label">This setup's record</p>
            <p class="ag-oc-meta">${esc(page.description)} — live ${page.wins}W/${page.trades - page.wins}L
            (${dataFunctions.formatMoney(page.totalPnl, t.currency)})${page.btTrades ?
            ' · backtest ' + page.btWins + 'W/' + (page.btTrades - page.btWins) + 'L' : ''}</p>` : ''}
        ${t.note ? `<p class="ag-oc-label">Your note</p><p class="ag-oc-reason">${esc(t.note)}</p>` : ''}
        <p class="ag-oc-label">Decision trail</p>
        ${trail.length ? trail.map(d => '<p class="ag-ask-trail">' +
            esc(dataFunctions.formatClock(d.at)) + ' · ' + esc(d.detail) + '</p>').join('')
            : '<p class="ag-oc-meta">no logged decisions in this trade\'s window</p>'}`;
    oc.querySelector('.ag-offcanvas-close').addEventListener('click',
        () => document.body.classList.remove('ag-offcanvas-open'));
    requestAnimationFrame(() => document.body.classList.add('ag-offcanvas-open'));
    window.agRenderTradeChart(t, document.getElementById('agOcRecordChart'));
}

// ── Trade chart: the actual index price around the trade, with the trade
// drawn on it (entry, exit, stop, target, held window). Theme-aware via
// the --ag-mark-* tokens. Fills a container element asynchronously.
window.agRenderTradeChart = async function (t, el) {
    if (!el || !t || !t.openedAt) return;
    const endTs = t.closedAt || Date.now();
    const pad = Math.max(30 * 60e3, (endTs - t.openedAt) * 0.25);
    let candles = await dataFunctions.getCandles(
        t.instrument, t.openedAt - pad, endTs + pad);
    if (candles.length < 5) {
        el.innerHTML = '<p class="ag-oc-meta">no candle history stored for this window</p>';
        return;
    }
    if (candles.length > 300) {
        const step = Math.ceil(candles.length / 300);
        candles = candles.filter((_, i) => i % step === 0);
    }
    const W = 320, H = 150, mL = 6, mR = 44, mT = 8, mB = 18;
    const t0 = candles[0].t, t1 = candles[candles.length - 1].t;
    let lo = Math.min(...candles.map(c => c.c), t.entry, t.exit || t.entry);
    let hi = Math.max(...candles.map(c => c.c), t.entry, t.exit || t.entry);
    const span0 = hi - lo || 1;
    [t.sl, t.tp].forEach(v => {   // include exits only if they don't squash the price
        if (v && v > lo - span0 && v < hi + span0) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    });
    const spanPad = (hi - lo) * 0.06 || 1;
    lo -= spanPad; hi += spanPad;
    const X = (ts) => mL + (ts - t0) / (t1 - t0 || 1) * (W - mL - mR);
    const Y = (v) => mT + (hi - v) / (hi - lo) * (H - mT - mB);
    const fmtP = (v) => v >= 1000 ? Math.round(v).toLocaleString('en-US') : v.toFixed(2);
    const fmtT = (ts) => new Date(ts).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });

    const line = candles.map((c, i) => (i ? 'L' : 'M') + X(c.t).toFixed(1) + ' ' + Y(c.c).toFixed(1)).join(' ');
    const area = line + ` L${X(t1).toFixed(1)} ${H - mB} L${X(t0).toFixed(1)} ${H - mB} Z`;
    const won = t.pnl > 0;
    const level = (v, cls, label) => (v && v > lo && v < hi) ?
        `<line x1="${mL}" x2="${W - mR}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="ag-tc-${cls}"/>` +
        `<text x="${W - mR + 3}" y="${(Y(v) + 3).toFixed(1)}" class="ag-tc-lbl ag-tc-lbl-${cls}">${label}</text>` : '';

    el.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" class="ag-trade-chart" role="img"
         aria-label="${t.instrument} price around this trade">
        <rect x="${X(t.openedAt).toFixed(1)}" y="${mT}" height="${H - mT - mB}"
              width="${(X(endTs) - X(t.openedAt)).toFixed(1)}" class="ag-tc-window"/>
        <path d="${area}" class="ag-tc-area"/>
        <path d="${line}" class="ag-tc-line"/>
        ${level(t.sl, 'stop', 'stop')}
        ${level(t.tp, 'target', 'target')}
        <circle cx="${X(t.openedAt).toFixed(1)}" cy="${Y(t.entry).toFixed(1)}" r="4" class="ag-tc-entry"/>
        ${t.closedAt && t.exit ? `<circle cx="${X(t.closedAt).toFixed(1)}" cy="${Y(t.exit).toFixed(1)}" r="4"
              class="${won ? 'ag-tc-exit-win' : 'ag-tc-exit-loss'}"/>` : ''}
        <text x="${W - mR + 3}" y="${(Y(t.entry) + 3).toFixed(1)}" class="ag-tc-lbl">entry</text>
        <text x="${mL}" y="${H - 4}" class="ag-tc-lbl">${fmtT(t0)}</text>
        <text x="${W - mR}" y="${H - 4}" class="ag-tc-lbl" text-anchor="end">${fmtT(t1)}</text>
        <text x="${W - mR + 3}" y="${mT + 8}" class="ag-tc-lbl">${fmtP(hi)}</text>
        <text x="${W - mR + 3}" y="${H - mB}" class="ag-tc-lbl">${fmtP(lo)}</text>
    </svg>`;
};
