/**
 * Argus — Risk & Settings
 * Reads/writes through dataFunctions.getRiskSettings()/saveRiskSettings().
 * Settings live in localStorage until the backend owns them; the form is the
 * contract the Stage 4 decision engine will consume.
 */

// Test instruments (decision log 2026-08-06): the three US indices first;
// FX/gold kept available for later experiments. Names are Exness Standard
// symbols (the 'm' suffix is theirs).
const AG_ALL_INSTRUMENTS = ['US500m', 'USTECm', 'US30m', 'EURUSDm', 'GBPUSDm', 'XAUUSDm'];

async function initializeSettings() {
    const settings = await dataFunctions.getRiskSettings();
    fillRiskForm(settings);
    renderEnvInfo();

    const form = document.getElementById('agRiskForm');
    if (form && !form.dataset.bound) {
        form.dataset.bound = 'true';
        form.addEventListener('submit', onRiskFormSubmit);

        const resetBtn = document.getElementById('agRiskReset');
        if (resetBtn) {
            resetBtn.addEventListener('click', async () => {
                localStorage.removeItem('argus_risk_settings');
                fillRiskForm(await dataFunctions.getRiskSettings());
                flashSaveNote('defaults restored');
            });
        }
    }

    initializeBrokerKey();
}

function fillRiskForm(s) {
    const set = (id, value) => {
        const el = document.getElementById(id);
        if (el) el.value = value;
    };
    set('agRiskPerTrade', s.riskPerTradePct);
    set('agMaxDailyLoss', s.maxDailyLossPct);
    set('agDailyTarget', s.dailyTarget ?? 0);
    set('agDailyStretch', s.dailyTargetStretch ?? 0);
    set('agGivebackPct', s.targetGivebackPct ?? 20);
    set('agLossPct', s.targetLossPct ?? 50);
    set('agMaxPositions', s.maxOpenPositions);
    set('agSentimentThreshold', s.sentimentThreshold);
    set('agDefaultSl', s.defaultSlPct);
    set('agDefaultTp', s.defaultTpPct);
    set('agPilotMinScore', s.pilotMinScore);
    set('agLotMultiplier', s.lotMultiplier);
    const pilotEl = document.getElementById('agPilotEnabled');
    if (pilotEl) pilotEl.checked = !!s.pilotEnabled;
    set('agWindowStart', s.tradingWindow.start);
    set('agWindowEnd', s.tradingWindow.end);

    renderDayBanked(s);

    const checksEl = document.getElementById('agInstrumentChecks');
    if (checksEl) {
        checksEl.innerHTML = AG_ALL_INSTRUMENTS.map(inst => `
            <div class="form-check form-check-inline">
                <input class="form-check-input" type="checkbox" id="agInst-${inst}" value="${inst}"
                    ${s.instruments.includes(inst) ? 'checked' : ''}>
                <label class="form-check-label" for="agInst-${inst}">${inst}</label>
            </div>`).join('');
    }
}

/** Today's target already hit? Say so, and offer the way back in — raising
 *  the target alone won't reopen the day, the lock has to be cleared. */
function renderDayBanked(s) {
    const el = document.getElementById('agDayBanked');
    if (!el) return;
    const today = new Date().toISOString().slice(0, 10);
    const banked = s.dayBankedOn === today;
    const soft = s.daySoftOn === today;
    if (!banked && !soft) {
        el.hidden = true;
        el.innerHTML = '';
        return;
    }
    const rand = (n) => 'R' + Math.round(n).toLocaleString('en-ZA');
    const target = Number(s.dailyTarget || 0);
    const stretch = Number(s.dailyTargetStretch || 0);
    const floor = target * (1 - Number(s.targetGivebackPct || 0) / 100);
    const msg = banked
        ? '<span class="text-success">Day banked — closed out and standing down.</span>'
        : '<span class="text-success">Target reached (' + rand(target) + ') — no new entries.</span>'
          + ' Open trades run to ' + rand(target + stretch)
          + ', floor ' + rand(floor) + '.';
    el.hidden = false;
    el.innerHTML = msg
        + ' <button type="button" class="btn btn-link btn-sm p-0 align-baseline" id="agResumeToday">Resume trading today</button>';
    document.getElementById('agResumeToday').addEventListener('click', async () => {
        const result = await dataFunctions.resumeTradingToday();
        if (result.success) {
            fillRiskForm(await dataFunctions.getRiskSettings());
            flashSaveNote('day reopened — argus trades again');
        } else {
            flashSaveNote('resume failed: ' + result.error);
        }
    });
}

async function onRiskFormSubmit(e) {
    e.preventDefault();

    const num = (id) => parseFloat(document.getElementById(id).value);
    const settings = {
        riskPerTradePct: num('agRiskPerTrade'),
        maxDailyLossPct: num('agMaxDailyLoss'),
        dailyTarget: num('agDailyTarget'),
        dailyTargetStretch: num('agDailyStretch'),
        targetGivebackPct: num('agGivebackPct'),
        targetLossPct: num('agLossPct'),
        maxOpenPositions: parseInt(document.getElementById('agMaxPositions').value, 10),
        sentimentThreshold: num('agSentimentThreshold'),
        defaultSlPct: num('agDefaultSl'),
        defaultTpPct: num('agDefaultTp'),
        pilotMinScore: num('agPilotMinScore'),
        lotMultiplier: num('agLotMultiplier'),
        pilotEnabled: document.getElementById('agPilotEnabled').checked,
        instruments: AG_ALL_INSTRUMENTS.filter(inst => {
            const el = document.getElementById('agInst-' + inst);
            return el && el.checked;
        }),
        tradingWindow: {
            start: document.getElementById('agWindowStart').value,
            end: document.getElementById('agWindowEnd').value,
            timezone: 'UTC'
        }
        // Kill switch lives in the header now (frieze), not this form.
    };

    const result = await dataFunctions.saveRiskSettings(settings);
    flashSaveNote(result.success
        ? (dataFunctions.isLive() ? 'saved — the bot reads these' : 'saved (local only — no backend)')
        : 'save failed: ' + result.error);
}

function flashSaveNote(text) {
    const note = document.getElementById('agRiskSaveNote');
    if (!note) return;
    note.textContent = text;
    setTimeout(() => { note.textContent = ''; }, 3500);
}

function renderEnvInfo() {
    const el = document.getElementById('agEnvInfo');
    if (!el) return;

    const esc = dataFunctions.escapeHtml;
    const rows = [
        ['Environment', esc(_appRouter.environment)],
        ['Backend', dataFunctions.isLive() ? esc(_appRouter.SupabaseUrl) : 'not connected — mock data'],
        ['Portal version', esc(_appRouter.version)],
        ['Mode', 'paper · demo only']
    ];
    el.innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('');
}

// ── MetaApi key desk ────────────────────────────────────────────────────
// Paste a new broker key, test it against MetaApi from this browser, then
// save it for the bot to pick up. The key is a secret: it is only ever held
// in the password field and passed to dataFunctions - never logged, never put
// in a URL or localStorage, and every result below is written with
// textContent, never innerHTML.

let agKeyTested = null;      // the exact key string that last passed Test

async function initializeBrokerKey() {
    agKeyTested = null;
    const form = document.getElementById('agKeyForm');
    if (!form) return;

    if (!form.dataset.bound) {
        form.dataset.bound = 'true';
        const input = document.getElementById('agKeyInput');
        const testBtn = document.getElementById('agKeyTest');
        const saveBtn = document.getElementById('agKeySave');

        // Any edit voids a previous test: Save only ever files the exact key
        // that passed.
        input.addEventListener('input', () => {
            agKeyTested = null;
            saveBtn.disabled = true;
            saveBtn.textContent = 'Save key';
            setKeyResult('', '');
        });
        testBtn.addEventListener('click', () => onKeyTest(input, testBtn, saveBtn));
        form.addEventListener('submit', (e) => onKeySave(e, input, testBtn, saveBtn));
    }

    if (!dataFunctions.isLive()) {
        document.getElementById('agKeyTest').disabled = true;
        setKeyResult('No backend connected - the key desk needs the database.', 'bad');
    }
    await renderKeyStatus();
    await renderKeyLog();
}

function setKeyResult(text, kind) {
    const el = document.getElementById('agKeyResult');
    if (!el) return;
    el.textContent = text;
    el.className = 'ag-key-result mt-2' + (kind === 'ok' ? ' ag-key-ok' : kind === 'bad' ? ' ag-key-bad' : '');
}

// How long the key lasts, read off the key itself, for the "saved anyway" text.
function offlineLife(token) {
    const ms = metaApiKey.expiryMs(token);
    return ms === null ? 'no expiry' : 'expires ' + agKeyDate(ms);
}

function agKeyDate(ms) {
    return new Date(ms).toLocaleDateString('en-ZA', { day: 'numeric', month: 'short', year: 'numeric' });
}

async function onKeyTest(input, testBtn, saveBtn) {
    const token = input.value.trim();
    agKeyTested = null;
    saveBtn.disabled = true;
    saveBtn.textContent = 'Save key';
    testBtn.disabled = true;
    setKeyResult('Testing against MetaApi...', '');
    const r = await dataFunctions.testMetaApiKey(token);
    testBtn.disabled = false;
    // The field was edited while MetaApi was answering: that answer is about
    // a different key.
    if (input.value.trim() !== token) return;
    if (!r.ok && r.stage === 'network') {
        // The browser could not reach MetaApi at all - that says nothing about
        // the key (it passed the offline shape/expiry checks), so Save is
        // offered, plainly labelled. The bot's own connect is then the test
        // and its answer shows in the log below. A verdict FROM MetaApi
        // (rejected, not found...) never gets this.
        agKeyTested = token;
        saveBtn.disabled = false;
        saveBtn.textContent = 'Save without testing';
        setKeyResult(r.message + '\nThe key looks valid (' + offlineLife(token) +
            '). You can save it anyway - the bot will try it and report back below.', 'bad');
        return;
    }
    if (!r.ok) {
        setKeyResult(r.message, 'bad');
        return;
    }
    agKeyTested = token;
    saveBtn.disabled = false;
    const a = r.account || {};
    const lines = ['Connection OK - MetaApi accepts this key.'];
    const who = [a.name, a.server].filter(Boolean).join(' on ');
    if (who) lines.push('Account: ' + who + (a.login ? ' (login ' + a.login + ')' : ''));
    if (a.state || a.connectionStatus) {
        lines.push('Account state: ' + [a.state, a.connectionStatus].filter(Boolean).join(' / '));
    }
    lines.push(r.never
        ? 'This key never expires - no renewal needed. Press Save key to use it.'
        : 'Key expires ' + agKeyDate(r.expiresAt) + ' (' + r.daysLeft + ' days). Press Save key to use it.');
    setKeyResult(lines.join('\n'), 'ok');
}

async function onKeySave(e, input, testBtn, saveBtn) {
    e.preventDefault();
    const token = input.value.trim();
    if (!agKeyTested || token !== agKeyTested) {
        setKeyResult('Test this exact key first.', 'bad');
        saveBtn.disabled = true;
        return;
    }
    saveBtn.disabled = true;
    testBtn.disabled = true;
    const before = await dataFunctions.getKeySubmissions({ limit: 1 });
    const baselineId = (before.rows[0] && before.rows[0].id) || 0;
    const res = await dataFunctions.submitMetaApiKey(token);
    testBtn.disabled = false;
    if (!res.success) {
        setKeyResult('Save failed: ' + res.error, 'bad');
        saveBtn.disabled = false;
        return;
    }
    input.value = '';
    agKeyTested = null;
    saveBtn.textContent = 'Save key';
    setKeyResult('Saved. Waiting for the bot to pick it up...', '');
    await awaitKeyVerdict(baselineId);
}

/** Poll the submission log until the bot has answered (or 90 seconds pass). */
async function awaitKeyVerdict(baselineId) {
    for (let i = 0; i < 30; i++) {
        await new Promise(resolve => setTimeout(resolve, 3000));
        if (!document.getElementById('agKeyResult')) return;      // left the page
        const { rows } = await dataFunctions.getKeySubmissions({ limit: 5 });
        const mine = rows.filter(r => r.id > baselineId).sort((a, b) => b.id - a.id)[0];
        if (mine && mine.status !== 'pending') {
            setKeyResult(mine.status === 'applied'
                ? 'The bot says: ' + (mine.result || 'applied')
                : 'The bot rejected it: ' + (mine.result || mine.status),
                mine.status === 'applied' ? 'ok' : 'bad');
            await renderKeyStatus();
            await renderKeyLog();
            return;
        }
    }
    setKeyResult('Saved, but the bot has not answered yet. It may be stopped - check its heartbeat on the dashboard.', 'bad');
    await renderKeyLog();
}

async function renderKeyStatus() {
    const el = document.getElementById('agKeyStatus');
    if (!el) return;
    const s = await dataFunctions.getBrokerKeyStatus();
    const rows = [];
    if (!s.live) {
        rows.push(['Key in use', 'no backend']);
    } else if (!s.known) {
        rows.push(['Key in use', 'not reported yet (the bot reports it when it starts)']);
    } else {
        if (s.never) {
            rows.push(['Key in use', 'never expires (unlimited key)']);
        } else {
            const left = s.daysLeft <= 0 ? 'EXPIRED' : s.daysLeft + ' days left' + (s.daysLeft <= 7 ? ' - renew now' : '');
            rows.push(['Key in use', 'expires ' + agKeyDate(s.expiresAt) + ' (' + left + ')']);
        }
        rows.push(['Saved in', s.source === 'portal' ? 'this page' : 'the settings file on the box']);
        rows.push(['Broker', s.brokerConnected ? 'connected' : 'not connected']);
    }
    el.replaceChildren();
    rows.forEach(([k, v]) => {
        const dt = document.createElement('dt');
        dt.textContent = k;
        const dd = document.createElement('dd');
        dd.textContent = v;
        el.append(dt, dd);
    });
}

async function renderKeyLog() {
    const el = document.getElementById('agKeyLog');
    if (!el) return;
    const { rows, unavailable } = await dataFunctions.getKeySubmissions({ limit: 5 });
    el.replaceChildren();
    const add = (text) => {
        const li = document.createElement('li');
        li.textContent = text;
        el.append(li);
    };
    if (unavailable) {
        if (dataFunctions.isLive()) add('Key desk not set up yet - the database migration has not been applied.');
        return;
    }
    rows.forEach(r => {
        const when = new Date(r.at).toLocaleString('en-ZA', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
        add(when + ' · ' + r.status + (r.result ? ' - ' + r.result : ''));
    });
}
