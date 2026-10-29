/**
 * Argus — Ask (ΔΙΚΗ: the trial)
 * 1. Why did this trade happen?  — the trade's reasoning + its decision trail
 * 2. Why is there no trade on X? — live diagnosis mirroring the pilot's gates
 * 3. Manual trade               — files an open_override command; the bot
 *                                 executes with full discipline and the
 *                                 playbook learns from the outcome.
 */

async function initializeAsk() {
    const esc = dataFunctions.escapeHtml;
    const [trades, rules, brains, playbook, decisions, status] = await Promise.all([
        dataFunctions.getTrades({ limit: 40 }),
        dataFunctions.getRiskSettings(),
        dataFunctions.getBrainState(),
        dataFunctions.getPlaybook(),
        dataFunctions.getRecentDecisions({ limit: 100 }),
        dataFunctions.getBotStatus()
    ]);

    // ── 1. the trade interrogation ──
    const tradeSel = document.getElementById('agAskTrade');
    const tradeAns = document.getElementById('agAskTradeAnswer');
    if (tradeSel) {
        tradeSel.innerHTML = trades.length
            ? trades.map((t, i) =>
                `<option value="${i}">${esc(t.instrument)} ${esc(t.side)} · ` +
                `${dataFunctions.formatClock(t.openedAt)} · ` +
                `${t.closedAt ? 'closed ' + dataFunctions.formatMoney(t.pnl, t.currency) : 'open'}</option>`).join('')
            : '<option>no trades yet</option>';
        const explain = () => {
            const t = trades[Number(tradeSel.value)];
            if (!t || !tradeAns) return;
            const trail = decisions.filter(d => d.instrument === t.instrument &&
                Math.abs(d.at - t.openedAt) < 12 * 3600e3);
            const isOverride = (t.reason || '').startsWith('OVERRIDE');
            tradeAns.innerHTML =
                '<p class="ag-ask-verdict">' + (isOverride
                    ? 'A human overruled the bot — argus executed under protest, with full discipline.'
                    : 'Argus traded its own conviction.') + '</p>' +
                '<dl class="ag-ask-dl">' +
                '<dt>The reasoning at entry</dt><dd>' + esc(t.reason || '—') + '</dd>' +
                (t.setupKey ? '<dt>Setup fingerprint</dt><dd>' + esc(t.setupKey) +
                    ' — its record decides if argus takes this setup again</dd>' : '') +
                '<dt>Risk taken</dt><dd>' + esc(dataFunctions.formatRandPerPoint(t.randPerPoint, t.currency)) +
                ', stop ' + (t.sl ?? '—') +
                ', target ' + (t.tp ?? '—') + '</dd>' +
                '<dt>Outcome</dt><dd>' + (t.closedAt
                    ? dataFunctions.formatMoney(t.pnl, t.currency) + ' after ' +
                      (t.holdHours != null ? t.holdHours + 'h' : '—')
                    : 'still open — floating ' + dataFunctions.formatMoney(t.pnl, t.currency)) + '</dd>' +
                '</dl>' +
                (trail.length ? '<p class="ag-ask-subhead">Decision trail (±12h)</p>' +
                    trail.slice(0, 6).map(d => '<p class="ag-ask-trail">' +
                        dataFunctions.formatClock(d.at) + ' · ' + esc(d.detail) + '</p>').join('') : '');
        };
        tradeSel.addEventListener('change', explain);
        if (trades.length) explain();
    }

    // ── 2. why no trade on X — mirror of the pilot's gates, in order ──
    const symSel = document.getElementById('agAskSymbol');
    const symAns = document.getElementById('agAskSymbolAnswer');
    const instruments = (rules && rules.instruments) || brains.map(b => b.symbol);
    if (symSel) {
        symSel.innerHTML = instruments.map(s => `<option>${esc(s)}</option>`).join('');
        const diagnose = () => {
            const sym = symSel.value;
            const b = brains.find(x => x.symbol === sym);
            const checks = [];
            const openHere = trades.find(t => !t.closedAt && t.instrument === sym);
            const score = b ? b.score : null;
            const min = rules ? rules.pilotMinScore : 0.5;
            if (!rules || !rules.pilotEnabled) checks.push(['blocked', 'The pilot switch is OFF — argus may not trade its own signals.']);
            if (rules && rules.killSwitch) checks.push(['blocked', 'Kill switch engaged — nothing trades until you release it.']);
            if (status && status.state === 'scheduled') checks.push(['blocked', 'Outside the run schedule — see the RUNNING dropdown.']);
            if (openHere) checks.push(['holding', 'Argus already holds a ' + openHere.side + ' here (' +
                dataFunctions.formatMoney(openHere.pnl, openHere.currency) + ' floating) — one position per instrument.']);
            if (b && Math.abs(score) < min) checks.push(['waiting',
                'Conviction ' + (score >= 0 ? '+' : '') + score.toFixed(2) + ' is below the ±' + min.toFixed(2) +
                ' bar — the evidence isn\'t strong enough to bet on yet.']);
            if (b && Math.abs(score) >= min && !openHere) {
                const side = score > 0 ? 'long' : 'short';
                const ind = b.indicators || {};
                const trend = (ind.ema_spread_pct || 0) >= 0 ? 'up' : 'down';
                const slug = String(ind.structure || 'mid-range').replace(' 2h ', ' ').replace(/ /g, '-');
                const key = side + '|trend-' + trend + '|' + slug;
                const page = playbook.find(p => p.setupKey === key);
                const banned = page && ((page.trades >= 5 && page.wins / page.trades < 0.35 && page.totalPnl < 0) ||
                    (page.trades < 5 && page.btTrades >= 10 && page.btWins / page.btTrades < 0.35 && page.btReturnPct < 0));
                if (banned) checks.push(['blocked', 'Conviction clears the bar, but the setup on offer (' +
                    key + ') is banned by the playbook: ' + page.wins + 'W/' + (page.trades - page.wins) +
                    'L live. Override on the Bot Brain page if you disagree.']);
                else checks.push(['ready', 'Conviction ' + (score >= 0 ? '+' : '') + score.toFixed(2) +
                    ' clears the ±' + min.toFixed(2) + ' bar and the setup is allowed — argus is attempting; if the broker session is closed it retries every 15 minutes.']);
            }
            const chip = { blocked: 'ag-chip-short', waiting: 'ag-chip-flat', holding: 'ag-chip-flat', ready: 'ag-chip-long' };
            symAns.innerHTML = checks.map(([kind, text]) =>
                '<p class="ag-ask-check"><span class="ag-chip ' + chip[kind] + '">' + kind + '</span> ' +
                esc(text) + '</p>').join('') || '<p>No reading yet — is the runner lit?</p>';
        };
        symSel.addEventListener('change', diagnose);
        if (instruments.length) diagnose();
    }

    // ── 3. manual trade via the command queue ──
    const mSym = document.getElementById('agManualSymbol');
    const mGo = document.getElementById('agManualGo');
    const mNote = document.getElementById('agManualNote');
    if (mSym) mSym.innerHTML = instruments.map(s => `<option>${esc(s)}</option>`).join('');
    if (mGo) mGo.addEventListener('click', async () => {
        mGo.disabled = true;
        const side = document.getElementById('agManualSide').value;
        const r = await dataFunctions.requestOverride(mSym.value, side);
        mNote.textContent = r.success
            ? 'Filed — argus executes within ~20 seconds with stops, targets and full lifecycle discipline. Watch it land on Overwatch.'
            : 'Failed: ' + r.error;
        mGo.disabled = false;
    });
}
