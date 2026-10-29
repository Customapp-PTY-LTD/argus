/**
 * Argus — Overwatch (dashboard)
 *
 * Everything renders from dataFunctions (mock-backed until the DB lands):
 *   - getBotStatus()        → connection/stage strip
 *   - getAccountSummary()   → stat tiles
 *   - getEquityCurve()      → SVG line chart (single series, crosshair tooltip)
 *   - getOpenPositions()    → positions list
 *   - getRecentDecisions()  → decision feed
 *
 * One bad call does not poison the others (Promise.allSettled).
 */

// Chart lookback windows. Key doubles as the button label.
const AG_EQUITY_RANGES = [
    ['1m', 60e3], ['5m', 300e3], ['15m', 900e3], ['30m', 1800e3],
    ['4h', 4 * 3600e3], ['24h', 24 * 3600e3], ['1w', 7 * 24 * 3600e3],
    ['1mo', 30 * 24 * 3600e3], ['3mo', 90 * 24 * 3600e3],
    ['6mo', 182 * 24 * 3600e3], ['1y', 365 * 24 * 3600e3]
];
const AG_RANGE_STORE = 'argus_equity_range';

function agEquityRange() {
    const key = localStorage.getItem(AG_RANGE_STORE) || '24h';
    return AG_EQUITY_RANGES.find(r => r[0] === key) || AG_EQUITY_RANGES[5];
}

function renderEquityRangeButtons() {
    const wrap = document.getElementById('agEquityRanges');
    if (!wrap) return;
    const activeKey = agEquityRange()[0];

    if (!wrap.dataset.wired) {
        wrap.dataset.wired = '1';
        wrap.classList.add('ag-range-dd');
        wrap.innerHTML =
            `<button type="button" class="ag-range-toggle" id="agRangeToggle"
                     aria-haspopup="listbox" aria-expanded="false" title="Chart range">
                <span id="agRangeLabel">${activeKey}</span><i class="fas fa-chevron-down"></i>
            </button>
            <div class="ag-range-menu" id="agRangeMenu" hidden role="listbox">` +
            AG_EQUITY_RANGES.map(([key]) =>
                `<button type="button" role="option" class="ag-range-item" data-range="${key}">${key}</button>`
            ).join('') +
            `</div>`;

        const toggle = wrap.querySelector('#agRangeToggle');
        const menu = wrap.querySelector('#agRangeMenu');
        const closeMenu = () => {
            menu.hidden = true;
            toggle.setAttribute('aria-expanded', 'false');
        };
        toggle.addEventListener('click', (e) => {
            e.stopPropagation();
            menu.hidden = !menu.hidden;
            toggle.setAttribute('aria-expanded', String(!menu.hidden));
        });
        menu.addEventListener('click', (e) => {
            const btn = e.target.closest('[data-range]');
            if (!btn) return;
            localStorage.setItem(AG_RANGE_STORE, btn.dataset.range);
            closeMenu();
            renderEquityRangeButtons();
            hydrateEquityChart();
        });
        // Outside click / Escape close — bound once for the session
        if (!window.__agRangeDismissBound) {
            window.__agRangeDismissBound = true;
            document.addEventListener('click', (e) => {
                const dd = document.getElementById('agEquityRanges');
                const m = document.getElementById('agRangeMenu');
                if (m && dd && !dd.contains(e.target)) m.hidden = true;
            });
            document.addEventListener('keydown', (e) => {
                if (e.key !== 'Escape') return;
                const m = document.getElementById('agRangeMenu');
                if (m) m.hidden = true;
            });
        }
    }

    const label = wrap.querySelector('#agRangeLabel');
    if (label) label.textContent = activeKey;
    wrap.querySelectorAll('.ag-range-item').forEach(b =>
        b.classList.toggle('active', b.dataset.range === activeKey));
}

async function initializeDashboard() {
    renderDashEyebrow();
    wireDashQuickLinks();
    renderEquityRangeButtons();

    // Chart colors come from the active theme; redraw when it changes.
    if (!window.__agDashThemeBound) {
        window.__agDashThemeBound = true;
        document.addEventListener('argus:theme-changed', () => {
            if (_appRouter.currentRoute === 'dashboard') hydrateEquityChart();
        });
    }
    await Promise.allSettled([
        hydrateDashStrip(),
        hydrateDashStats(),
        hydrateEquityChart(),
        hydrateDashPositions(),
        hydrateDashDecisions(),
        hydrateEconEvents()
    ]);
}

async function hydrateEconEvents() {
    const wrap = document.getElementById('agEconEvents');
    if (!wrap) return;
    const events = await dataFunctions.getEconEvents({ limit: 8 });
    const esc = dataFunctions.escapeHtml;
    if (!events.length) {
        wrap.innerHTML = '<div class="ag-empty"><i class="fas fa-calendar-check"></i>' +
            'No scheduled US releases on the calendar — argus refreshes it every few hours.</div>';
        return;
    }
    const impactChip = (impact) => impact === 'High'
        ? '<span class="ag-chip ag-chip-short">high</span>'
        : impact === 'Medium'
            ? '<span class="ag-chip ag-chip-flat">medium</span>'
            : '<span class="ag-chip ag-chip-flat">low</span>';
    wrap.innerHTML = '<div class="table-responsive"><table class="table table-sm ag-table mb-0">' +
        '<thead><tr><th>When</th><th>Release</th><th>Impact</th><th>Forecast</th></tr></thead><tbody>' +
        events.map(e => {
            const mins = Math.round((e.at - Date.now()) / 60000);
            const when = mins <= 0 ? 'now' :
                mins < 60 ? 'in ' + mins + 'm' :
                mins < 24 * 60 ? 'in ' + Math.round(mins / 60) + 'h' :
                'in ' + Math.round(mins / (24 * 60)) + 'd';
            return '<tr><td title="' + esc(dataFunctions.formatClock(e.at)) + '">' + when + '</td>' +
                '<td>' + esc(e.title) + '</td>' +
                '<td>' + impactChip(e.impact) + '</td>' +
                '<td>' + esc(e.forecast || '—') + '</td></tr>';
        }).join('') + '</tbody></table></div>' +
        '<p class="ag-brain-hint mt-2 mb-0">Argus stands aside from 10 minutes before to 5 minutes after ' +
        'every high-impact release — scheduled news whipsaw is untradeable for a trend model.</p>';
}

function renderDashEyebrow() {
    const el = document.getElementById('agDashEyebrow');
    if (el) {
        el.textContent = 'overwatch · ΠΑΝΟΠΤΗΣ — ' + new Date().toLocaleDateString('en-GB', {
            weekday: 'long', day: 'numeric', month: 'long'
        });
    }
}

function wireDashQuickLinks() {
    document.querySelectorAll('.ag-dash [data-route]').forEach(a => {
        if (a.dataset.wired) return;  // init re-runs on auto-refresh
        a.dataset.wired = '1';
        a.addEventListener('click', (e) => {
            e.preventDefault();
            _appRouter.routeTo(a.getAttribute('data-route'));
        });
    });
}

async function hydrateDashStrip() {
    const status = await dataFunctions.getBotStatus();

    const setChip = (id, text, cls) => {
        const el = document.getElementById(id);
        if (!el) return;
        el.textContent = text;
        el.className = 'ag-chip ' + cls;
    };

    setChip('agDashBotState',
        status.state === 'stale' ? 'stale — no heartbeat' : status.state,
        status.state === 'running' ? 'ag-chip-long' :
        status.state === 'stale' ? 'ag-chip-amber' :
        status.state === 'error' ? 'ag-chip-short' : 'ag-chip-flat');
    setChip('agDashBroker', status.brokerConnected ? 'connected' : 'not connected',
        status.brokerConnected ? 'ag-chip-long' : 'ag-chip-flat');
    setChip('agDashNews', status.newsFeedConnected ? 'connected' : 'not connected',
        status.newsFeedConnected ? 'ag-chip-long' : 'ag-chip-flat');

    const stageEl = document.getElementById('agDashStage');
    if (stageEl) stageEl.textContent = status.stage;
}

async function hydrateDashStats() {
    const [acc, positions, status, trades] = await Promise.all([
        dataFunctions.getAccountSummary(),
        dataFunctions.getOpenPositions(),
        dataFunctions.getBotStatus(),
        dataFunctions.getTrades({ limit: 100 })
    ]);
    const syncedAt = status && status.lastHeartbeat
        ? 'synced ' + dataFunctions.formatClock(status.lastHeartbeat)
        : '';

    const setValue = (id, text, signedValue) => {
        const el = document.getElementById(id);
        if (!el) return;
        el.textContent = text;
        if (signedValue !== undefined) {
            el.classList.toggle('is-pos', signedValue > 0);
            el.classList.toggle('is-neg', signedValue < 0);
        }
    };
    const setMeta = (id, text) => {
        const el = document.getElementById(id);
        if (el) el.textContent = text;
    };

    if (!acc) {
        // Live backend, but no broker account snapshot yet (Stage 1 not started).
        setValue('agStatEquity', '—');
        setValue('agStatOpenPnl', '—', 0);
        setValue('agStatTodayPnl', '—', 0);
        setMeta('agStatBalance', 'awaiting broker connection (Stage 1)');
        setMeta('agStatMargin', 'awaiting broker connection');
    } else {
        // Open P&L comes from the SAME rows the positions panel and trades
        // page read — one source of truth, one timestamp. The snapshot
        // feeds only equity/balance.
        const currency = positions.length ? positions[0].currency : acc.currency;
        const floating = positions.reduce((sum, p) => sum + p.pnl, 0);
        const todayStart = new Date(); todayStart.setHours(0, 0, 0, 0);
        const realizedToday = trades
            .filter(t => t.closedAt && t.closedAt >= todayStart.getTime())
            .reduce((sum, t) => sum + t.pnl, 0);
        const todayPnl = realizedToday + floating;

        setValue('agStatEquity', dataFunctions.formatMoney(acc.equity, acc.currency));
        setValue('agStatOpenPnl', dataFunctions.formatSignedMoney(floating, currency), floating);
        setValue('agStatTodayPnl', dataFunctions.formatSignedMoney(todayPnl, currency), todayPnl);
        setMeta('agStatBalance', 'balance ' + dataFunctions.formatMoney(acc.balance, acc.currency));
        setMeta('agStatMargin', syncedAt || ('margin used ' + dataFunctions.formatMoney(acc.marginUsed, acc.currency)));
    }

    setValue('agStatPositions', String(positions.length));
    const longs = positions.filter(p => p.side === 'long').length;
    setMeta('agStatPositionsMeta', positions.length
        ? longs + ' long · ' + (positions.length - longs) + ' short'
        : 'none open');
}

/**
 * Single-series equity line: 2px validated amber mark on the panel surface,
 * recessive grid, direct label on the last point, crosshair + tooltip hover.
 */
async function hydrateEquityChart() {
    const svg = document.getElementById('agEquityChart');
    const wrap = document.getElementById('agEquityWrap');
    const tip = document.getElementById('agEquityTip');
    if (!svg || !wrap) return;

    const [rangeKey, rangeMs] = agEquityRange();
    const points = await dataFunctions.getEquityCurve({ sinceMs: rangeMs });
    // Keep the svg alive through empty states so auto-refresh can draw the
    // chart the moment snapshots exist.
    let emptyMsg = wrap.querySelector('.ag-empty');
    if (points.length < 2) {
        svg.style.display = 'none';
        if (!emptyMsg) {
            emptyMsg = document.createElement('div');
            emptyMsg.className = 'ag-empty';
            wrap.appendChild(emptyMsg);
        }
        emptyMsg.innerHTML = '<i class="fas fa-chart-line"></i>' +
            'Not enough snapshots in the last ' + rangeKey +
            ' — the runner records one whenever equity moves.';
        return;
    }
    if (emptyMsg) emptyMsg.remove();
    svg.style.display = '';

    const W = svg.clientWidth || wrap.clientWidth || 560;
    const H = 220;
    const PAD = { top: 14, right: 64, bottom: 22, left: 10 };
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);

    const values = points.map(p => p.equity);
    const min = Math.min.apply(null, values);
    const max = Math.max.apply(null, values);
    const span = (max - min) || 1;
    // Pad the domain so the line doesn't kiss the panel edges
    const yMin = min - span * 0.15;
    const yMax = max + span * 0.15;

    // X positions by actual time — snapshots are irregular (one per equity
    // move), so index spacing would distort the shape.
    const t0 = points[0].t;
    const tSpan = (points[points.length - 1].t - t0) || 1;
    const x = p => PAD.left + ((p.t - t0) / tSpan) * (W - PAD.left - PAD.right);
    const y = v => PAD.top + (1 - (v - yMin) / (yMax - yMin)) * (H - PAD.top - PAD.bottom);

    const fmtTime = (t) => {
        const d = new Date(t);
        if (rangeMs <= 24 * 3600e3) {
            return d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
        }
        if (rangeMs <= 7 * 24 * 3600e3) {
            return d.toLocaleDateString('en-GB', { weekday: 'short' }) + ' ' +
                d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
        }
        return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
    };

    // Mark colors are theme tokens (validated per surface in css/main.css)
    const css = getComputedStyle(document.documentElement);
    const token = (name, fallback) => (css.getPropertyValue(name) || '').trim() || fallback;
    const MARK = token('--ag-mark-amber', '#b58224');
    const MARK_FILL = token('--ag-mark-amber-fill', 'rgba(181, 130, 36, 0.10)');
    const GRID = token('--ag-border-soft', '#1a2030');
    const HALO = token('--ag-panel', '#11151f');
    const FAINT = token('--ag-text-faint', '#5c6478');
    const ACCENT = token('--ag-accent', '#e8b04b');
    const ns = 'http://www.w3.org/2000/svg';
    const el = (tag, attrs) => {
        const node = document.createElementNS(ns, tag);
        for (const k in attrs) node.setAttribute(k, attrs[k]);
        return node;
    };

    svg.innerHTML = '';

    // Recessive grid: three horizontal rules with right-edge value labels
    [0.25, 0.5, 0.75].forEach(f => {
        const v = yMin + f * (yMax - yMin);
        const gy = y(v);
        svg.appendChild(el('line', { x1: PAD.left, x2: W - PAD.right, y1: gy, y2: gy, stroke: GRID, 'stroke-width': 1 }));
        const label = el('text', {
            x: W - PAD.right + 8, y: gy + 3, fill: FAINT,
            'font-size': 10, 'font-family': 'IBM Plex Mono, monospace'
        });
        // Tight ranges need decimals or gridline labels collide as duplicates
        label.textContent = (yMax - yMin) < 50
            ? v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
            : Math.round(v).toLocaleString('en-US');
        svg.appendChild(label);
    });

    const linePath = points.map((p, i) => (i === 0 ? 'M' : 'L') + x(p).toFixed(1) + ' ' + y(p.equity).toFixed(1)).join(' ');

    // Soft area fill under the line, anchored to the plot floor
    const floor = H - PAD.bottom;
    svg.appendChild(el('path', {
        d: linePath + ` L ${x(points[points.length - 1]).toFixed(1)} ${floor} L ${x(points[0]).toFixed(1)} ${floor} Z`,
        fill: MARK_FILL, stroke: 'none'
    }));
    svg.appendChild(el('path', {
        d: linePath, fill: 'none', stroke: MARK, 'stroke-width': 2,
        'stroke-linejoin': 'round', 'stroke-linecap': 'round'
    }));

    // Direct label on the last point only (selective labeling)
    const last = points[points.length - 1];
    svg.appendChild(el('circle', { cx: x(last), cy: y(last.equity), r: 3.5, fill: MARK, stroke: HALO, 'stroke-width': 2 }));
    const lastLabel = el('text', {
        x: W - PAD.right + 8, y: y(last.equity) + 3, fill: ACCENT,
        'font-size': 11, 'font-weight': 600, 'font-family': 'IBM Plex Mono, monospace'
    });
    lastLabel.textContent = (yMax - yMin) < 50
        ? last.equity.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
        : Math.round(last.equity).toLocaleString('en-US');
    svg.appendChild(lastLabel);

    // Crosshair + tooltip hover layer
    const crosshair = el('line', { y1: PAD.top, y2: floor, stroke: FAINT, 'stroke-width': 1, 'stroke-dasharray': '3 3', visibility: 'hidden' });
    const hoverDot = el('circle', { r: 4, fill: MARK, stroke: HALO, 'stroke-width': 2, visibility: 'hidden' });
    svg.appendChild(crosshair);
    svg.appendChild(hoverDot);

    const onMove = (evt) => {
        const rect = svg.getBoundingClientRect();
        const mx = (evt.clientX - rect.left) * (W / rect.width);
        // Nearest point by drawn x — snapshots are irregular in time
        let i = 0, best = Infinity;
        for (let k = 0; k < points.length; k++) {
            const d = Math.abs(x(points[k]) - mx);
            if (d < best) { best = d; i = k; }
        }
        const p = points[i];
        const px = x(p), py = y(p.equity);

        crosshair.setAttribute('x1', px);
        crosshair.setAttribute('x2', px);
        crosshair.setAttribute('visibility', 'visible');
        hoverDot.setAttribute('cx', px);
        hoverDot.setAttribute('cy', py);
        hoverDot.setAttribute('visibility', 'visible');

        if (tip) {
            tip.innerHTML = '<span class="tip-label">' + fmtTime(p.t) + '</span>' +
                dataFunctions.formatMoney(p.equity, 'USD');
            tip.style.display = 'block';
            const tipX = Math.min(px / W * rect.width + 12, rect.width - 110);
            tip.style.left = tipX + 'px';
            tip.style.top = (py / H * rect.height - 14) + 'px';
        }
    };
    const onLeave = () => {
        crosshair.setAttribute('visibility', 'hidden');
        hoverDot.setAttribute('visibility', 'hidden');
        if (tip) tip.style.display = 'none';
    };
    svg.addEventListener('mousemove', onMove);
    svg.addEventListener('mouseleave', onLeave);
}

async function hydrateDashPositions() {
    const listEl = document.getElementById('agPositionsList');
    if (!listEl) return;

    const [positions, states, rules] = await Promise.all([
        dataFunctions.getOpenPositions(),
        dataFunctions.getBrainState(),
        dataFunctions.getRiskSettings()
    ]);
    const esc = dataFunctions.escapeHtml;

    if (!positions.length) {
        // Empty is a decision, not an absence — say why, and offer the
        // human the override right here.
        let why = 'awaiting broker connection.';
        let overrides = '';
        if (rules && rules.killSwitch) {
            why = 'the kill switch is engaged — argus will not open anything until it is released.';
        } else if (rules && !rules.pilotEnabled) {
            why = 'the pilot is off — argus only trades when commanded.';
        } else if (rules && states.length) {
            const list = states.map(s =>
                s.symbol + ' ' + (s.score >= 0 ? '+' : '') + s.score.toFixed(2)).join(' · ');
            why = 'every conviction is below the ±' + rules.pilotMinScore.toFixed(2) +
                ' trade threshold (' + list + '). Argus opens a position at the next ' +
                'signal that clears it — or override below.';
            overrides = states
                .filter(s => Math.abs(s.score) >= 0.05)
                .map(s => {
                    const side = s.score >= 0 ? 'long' : 'short';
                    return `<button type="button" class="ag-override-btn" data-symbol="${esc(s.symbol)}"
                                    data-side="${side}"
                                    title="Overrule the threshold: argus trades this at minimum size with stops, target and time discipline">
                                ${esc(s.symbol)} — ${side} @ ${(s.score >= 0 ? '+' : '') + s.score.toFixed(2)}
                            </button>`;
                }).join('');
        }
        listEl.innerHTML = '<div class="ag-empty"><i class="fas fa-moon"></i>' +
            'No open positions — ' + esc(why) +
            (overrides ? '<div>' + overrides + '</div>' : '') + '</div>';

        if (!listEl.dataset.overrideWired) {
            listEl.dataset.overrideWired = '1';
            listEl.addEventListener('click', async (e) => {
                const btn = e.target.closest('.ag-override-btn');
                if (!btn) return;
                btn.disabled = true;
                const r = await dataFunctions.requestOverride(btn.dataset.symbol, btn.dataset.side);
                btn.textContent = r.success
                    ? 'filed — argus executes within ~20s'
                    : 'failed: ' + r.error;
            });
        }
        return;
    }

    listEl.innerHTML = positions.map((p, i) => {
        const sideChip = p.side === 'long'
            ? '<span class="ag-chip ag-chip-long">long</span>'
            : '<span class="ag-chip ag-chip-short">short</span>';
        const pnlClass = p.pnl >= 0 ? 'ag-pos' : 'ag-neg';
        return `
            <div class="ag-pos-row ag-pos-clickable" data-pos="${i}" title="click to inspect, retune or close">
                <span class="ag-pos-instrument">${esc(p.instrument)}</span>
                ${sideChip}
                <span class="ag-pos-detail">${esc(dataFunctions.formatRandPerPoint(p.randPerPoint, p.currency))} @ ${p.entry} · ${esc(dataFunctions.formatClock(p.openedAt))}</span>
                <span class="ag-pos-pnl ${pnlClass}">${esc(dataFunctions.formatSignedMoney(p.pnl, p.currency))}</span>
            </div>`;
    }).join('');

    if (!listEl.dataset.inspectWired) {
        listEl.dataset.inspectWired = '1';
        listEl.addEventListener('click', (e) => {
            const row = e.target.closest('.ag-pos-clickable');
            if (row) openTradeInspector(positions[Number(row.dataset.pos)]);
        });
    } else {
        listEl._positions = positions;
    }
    listEl._positions = positions;
}

// ── Trade inspector: offcanvas — reasoning, retune exits, note, close ──
function openTradeInspector(p) {
    if (!p) return;
    const esc = dataFunctions.escapeHtml;
    let oc = document.getElementById('agTradeOffcanvas');
    if (!oc) {
        oc = document.createElement('div');
        oc.id = 'agTradeOffcanvas';
        oc.className = 'ag-offcanvas';
        document.body.appendChild(oc);
        const backdrop = document.createElement('div');
        backdrop.id = 'agOffcanvasBackdrop';
        backdrop.className = 'ag-offcanvas-backdrop';
        backdrop.addEventListener('click', closeTradeInspector);
        document.body.appendChild(backdrop);
    }
    oc.innerHTML = `
        <div class="ag-offcanvas-head">
            <strong>${esc(p.instrument)} ${esc(p.side)}</strong>
            <span class="${p.pnl >= 0 ? 'ag-pos' : 'ag-neg'}">${esc(dataFunctions.formatSignedMoney(p.pnl, p.currency))}</span>
            <button type="button" class="ag-offcanvas-close" aria-label="Close panel">&times;</button>
        </div>
        <p class="ag-oc-label">Argus's reasoning</p>
        <p class="ag-oc-reason">${esc(p.reason || '—')}</p>
        <p class="ag-oc-meta">${esc(dataFunctions.formatRandPerPoint(p.randPerPoint, p.currency))} @ ${p.entry} · opened ${esc(dataFunctions.formatClock(p.openedAt))}
           · <strong>held ${(() => { const h = (Date.now() - p.openedAt) / 3600e3;
               return h < 1 ? Math.round(h * 60) + 'm' : h.toFixed(1) + 'h'; })()}</strong>
           · peak ${(p.peakPct >= 0 ? '+' : '')}${p.peakPct.toFixed(2)}%</p>
        <div class="ag-oc-chart" id="agOcInspectorChart"></div>
        <p class="ag-oc-label">Exits — edit and apply</p>
        <div class="ag-oc-grid">
            <label>Stop loss <input type="number" step="0.1" id="agOcSl" value="${p.sl ?? ''}"></label>
            <label>Take profit <input type="number" step="0.1" id="agOcTp" value="${p.tp ?? ''}"></label>
        </div>
        ${p.estTpUsd != null || p.estSlUsd != null ? `
        <p class="ag-oc-meta">${p.estTpUsd != null ? 'if target hits: <strong class="ag-pos">≈ +' +
            esc(dataFunctions.formatMoney(Math.abs(p.estTpUsd), p.currency)) + '</strong>' : ''}
           ${p.estSlUsd != null ? ' · if stop hits: <strong class="ag-neg">≈ −' +
            esc(dataFunctions.formatMoney(Math.abs(p.estSlUsd), p.currency)) + '</strong>' : ''}</p>` : ''}
        <button type="button" class="btn btn-primary btn-sm w-100 mt-2" id="agOcApply">Apply new exits</button>
        <p class="ag-oc-label mt-3">Your note on this trade</p>
        <textarea id="agOcNote" class="form-control form-control-sm" rows="2"
                  placeholder="what you see that argus might not">${esc(p.note || '')}</textarea>
        <button type="button" class="btn btn-outline-secondary btn-sm w-100 mt-1" id="agOcSaveNote">Save note</button>
        <hr>
        <button type="button" class="ag-kill-btn w-100" id="agOcClose">
            <i class="fas fa-hand"></i><span>close this position now</span>
        </button>
        <p class="ag-oc-note" id="agOcStatus">Changes go through the command queue — argus applies them within ~20s and logs a decision.</p>`;
    oc.querySelector('.ag-offcanvas-close').addEventListener('click', closeTradeInspector);
    const say = (t) => { const s = document.getElementById('agOcStatus'); if (s) s.textContent = t; };
    document.getElementById('agOcApply').addEventListener('click', async () => {
        const sl = parseFloat(document.getElementById('agOcSl').value) || null;
        const tp = parseFloat(document.getElementById('agOcTp').value) || null;
        const r = await dataFunctions.requestModifyPosition(p.instrument, p.id, sl, tp);
        say(r.success ? 'Filed — new exits land at the broker within ~20s.' : 'Failed: ' + r.error);
    });
    document.getElementById('agOcSaveNote').addEventListener('click', async () => {
        const r = await dataFunctions.saveTradeNote(p.id, document.getElementById('agOcNote').value);
        say(r.success ? 'Note saved onto the trade.' : 'Failed: ' + r.error);
    });
    document.getElementById('agOcClose').addEventListener('click', async () => {
        const r = await dataFunctions.requestClosePosition(p.instrument, p.id);
        if (!r.success) { say('Failed: ' + r.error); return; }
        // Close FIRST, ask why second — the reason becomes graded data.
        const oc2 = document.getElementById('agTradeOffcanvas');
        oc2.innerHTML = `
            <div class="ag-offcanvas-head">
                <strong>Closed. Why?</strong>
                <button type="button" class="ag-offcanvas-close" aria-label="Close panel">&times;</button>
            </div>
            <p class="ag-oc-meta">Your reason gets graded against what the market does next —
            reasons that keep being right become bot rules.</p>
            <div class="ag-reason-chips">
                <button data-r="profit-for-time">Great profit for the time held</button>
                <button data-r="thesis-dead">The thesis is dead — momentum gone</button>
                <button data-r="event-risk">Event/news risk ahead</button>
                <button data-r="structure-top">Chart looks toppy / at resistance</button>
                <button data-r="gut">Gut feel / other</button>
            </div>
            <textarea id="agOcReasonText" class="form-control form-control-sm mt-2" rows="2"
                      placeholder="optional: say it in your own words"></textarea>
            <button type="button" class="btn btn-primary btn-sm w-100 mt-2" id="agOcReasonSave">Save reason</button>
            <p class="ag-oc-note" id="agOcStatus"></p>`;
        oc2.querySelector('.ag-offcanvas-close').addEventListener('click', closeTradeInspector);
        let chosen = null;
        oc2.querySelectorAll('.ag-reason-chips button').forEach(b =>
            b.addEventListener('click', () => {
                chosen = b.dataset.r;
                oc2.querySelectorAll('.ag-reason-chips button').forEach(x =>
                    x.classList.toggle('active', x === b));
            }));
        document.getElementById('agOcReasonSave').addEventListener('click', async () => {
            const text = document.getElementById('agOcReasonText').value.trim();
            const reason = (chosen || 'unspecified') + (text ? ': ' + text : '');
            const rr = await dataFunctions.saveCloseReason(p.id, reason);
            const s = document.getElementById('agOcStatus');
            if (!rr.success) { if (s) s.textContent = 'Failed: ' + rr.error; return; }
            if (s) s.textContent = 'Saved — reality grades this call over the next horizon. ✓';
            setTimeout(() => {
                closeTradeInspector();
                hydrateDashPositions();
            }, 900);
        });
    });
    requestAnimationFrame(() => document.body.classList.add('ag-offcanvas-open'));
    if (window.agRenderTradeChart) {
        window.agRenderTradeChart(p, document.getElementById('agOcInspectorChart'));
    }
}

function closeTradeInspector() {
    document.body.classList.remove('ag-offcanvas-open');
}

async function hydrateDashDecisions() {
    const feedEl = document.getElementById('agDecisionsFeed');
    if (!feedEl) return;

    const decisions = await dataFunctions.getRecentDecisions({ limit: 8 });
    const esc = dataFunctions.escapeHtml;

    if (!decisions.length) {
        feedEl.innerHTML = '<div class="ag-empty"><i class="fas fa-scroll"></i>The scroll is blank — no decisions logged yet.</div>';
        return;
    }

    const actionChip = (action) => {
        if (action === 'open-long') return '<span class="ag-chip ag-chip-long">open long</span>';
        if (action === 'open-short') return '<span class="ag-chip ag-chip-short">open short</span>';
        if (action === 'close') return '<span class="ag-chip ag-chip-amber">close</span>';
        return '<span class="ag-chip ag-chip-flat">' + action + '</span>';
    };

    feedEl.innerHTML = decisions.map(d => `
        <div class="ag-decision-row${d.instrument !== 'ALL' ? ' ag-pos-clickable' : ''}"
             data-inst="${esc(d.instrument)}" data-at="${d.at}"
             ${d.instrument !== 'ALL' ? 'title="click for the trade behind this decision"' : ''}>
            <span class="ag-decision-time" title="${esc(dataFunctions.formatTimeAgo(d.at))}">${esc(dataFunctions.formatClock(d.at))}</span>
            <span class="ag-decision-instrument">${esc(d.instrument)}</span>
            ${actionChip(d.action)}
            <span class="ag-decision-detail">${esc(d.detail)}</span>
        </div>`).join('');

    if (!feedEl.dataset.recordWired && window.agOpenTradeForContext) {
        feedEl.dataset.recordWired = '1';
        feedEl.addEventListener('click', (e) => {
            const row = e.target.closest('.ag-decision-row[data-inst]');
            if (row && row.dataset.inst !== 'ALL') {
                window.agOpenTradeForContext(row.dataset.inst, Number(row.dataset.at));
            }
        });
    }
}
