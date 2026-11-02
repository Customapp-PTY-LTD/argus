/**
 * Data Functions Module
 * The ONLY data access layer modules may use — following the WebPortals /
 * FruitLive module pattern. Modules never fetch or query anything directly;
 * they call dataFunctions.* and render what comes back.
 *
 * THERE IS NO DATABASE YET. Every getter serves from the MOCK dataset below
 * and stamps its result with { source: 'mock' }. When the Python backend +
 * DB land, replace the bodies of the getters (and flip isLive()) — module
 * code should not need to change.
 *
 * The mock figures are illustrative sample data, not real trading history:
 * the project is pre-Stage-1 and nothing has ever traded (see control/).
 */

var _dataFunctions = function () {

    // ── Mock dataset ────────────────────────────────────────────────────
    // Shaped to match the planned SQLite schema (docs/plan.md): decisions,
    // trades, signals, backtests. Timestamps are relative to "now" so the
    // portal always looks alive in demos.
    const HOUR = 3600 * 1000;
    const now = Date.now();

    const MOCK = {
        botStatus: {
            state: 'standby',            // running | standby | paused | error
            stage: 'Pre-Stage 1',
            mode: 'paper',
            broker: null,                 // unsettled — see control/open-questions.md
            brokerConnected: false,
            newsFeedConnected: false,
            lastHeartbeat: null
        },
        // Account is ZAR-denominated (SA broker demo). Instruments stay quoted
        // in their own terms; P&L converts to the account currency. USD-based
        // accounts are a later concern — the currency field is already threaded
        // through so nothing else changes when they arrive.
        accountSummary: {
            currency: 'ZAR',
            balance: 180000.00,
            equity: 183315.60,
            marginUsed: 5625.00,
            openPnl: 3315.60,
            todayPnl: 769.50,
            broker: 'Demo (broker TBD)'
        },
        equityCurve: Array.from({ length: 30 }, (_, i) => {
            // Gentle upward drift with drawdowns — sample shape only.
            const drift = [0, 12, 4, -18, -6, 22, 35, 28, 44, 31, 26, 58, 71, 64,
                80, 66, 52, 75, 91, 84, 102, 96, 118, 109, 131, 122, 146, 158, 149, 184.2];
            return {
                t: now - (29 - i) * 24 * HOUR,
                equity: 180000 + drift[i] * 18
            };
        }),
        openPositions: [
            { id: 'P-104', instrument: 'EURUSD', side: 'long', lots: 0.10, entry: 1.0842, current: 1.0871, pnl: 522.00, openedAt: now - 5 * HOUR, reason: 'ECB dovish headline scored +0.62; RSI 41 confirmed room to run.' },
            { id: 'P-105', instrument: 'XAUUSD', side: 'long', lots: 0.05, entry: 2412.80, current: 2431.10, pnl: 1647.00, openedAt: now - 3 * HOUR, reason: 'Risk-off cluster in Middle-East wires (+0.71 avg over 4 headlines).' },
            { id: 'P-106', instrument: 'GBPUSD', side: 'short', lots: 0.10, entry: 1.2698, current: 1.2704, pnl: -108.00, openedAt: now - 1 * HOUR, reason: 'BoE cut odds repriced after CPI miss; sentiment -0.55, MACD rolling over.' }
        ],
        decisions: [
            { at: now - 0.4 * HOUR, instrument: 'GBPUSD', action: 'hold', detail: 'Signal -0.31 below action threshold (0.45). No trade.' },
            { at: now - 1 * HOUR, instrument: 'GBPUSD', action: 'open-short', detail: 'CPI miss headlines, sentiment -0.55; MACD cross down. Opened 0.10 lots.' },
            { at: now - 2.1 * HOUR, instrument: 'USDJPY', action: 'skip', detail: 'Signal +0.48 above threshold but spread > max allowed at news time.' },
            { at: now - 3 * HOUR, instrument: 'XAUUSD', action: 'open-long', detail: 'Risk-off cluster +0.71; ATR-sized stop 1.2%. Opened 0.05 lots.' },
            { at: now - 4.6 * HOUR, instrument: 'EURUSD', action: 'close', detail: 'Take-profit hit at +38 pips on P-103. Logged outcome for retraining set.' },
            { at: now - 5 * HOUR, instrument: 'EURUSD', action: 'open-long', detail: 'ECB dovish headline +0.62; RSI 41. Opened 0.10 lots.' }
        ],
        signals: [
            { at: now - 0.3 * HOUR, source: 'Reuters', headline: 'Fed officials signal patience on further rate moves', instruments: ['EURUSD', 'XAUUSD'], score: 0.18, actioned: false },
            { at: now - 0.9 * HOUR, source: 'RSS · FT', headline: 'UK inflation cools faster than forecast in July', instruments: ['GBPUSD'], score: -0.55, actioned: true },
            { at: now - 1.6 * HOUR, source: 'NewsAPI', headline: 'Oil jumps 2% as supply concerns resurface', instruments: ['USDCAD'], score: 0.44, actioned: false },
            { at: now - 2.1 * HOUR, source: 'Reuters', headline: 'Yen slides as BoJ keeps ultra-loose policy unchanged', instruments: ['USDJPY'], score: 0.48, actioned: false },
            { at: now - 3.2 * HOUR, source: 'RSS · Al Jazeera', headline: 'Regional tensions escalate after overnight strikes', instruments: ['XAUUSD'], score: 0.71, actioned: true },
            { at: now - 4.4 * HOUR, source: 'NewsAPI', headline: 'Eurozone PMIs beat expectations across the board', instruments: ['EURUSD'], score: 0.36, actioned: false },
            { at: now - 5.1 * HOUR, source: 'Reuters', headline: 'ECB minutes hint at slower tightening path ahead', instruments: ['EURUSD'], score: 0.62, actioned: true },
            { at: now - 6.8 * HOUR, source: 'RSS · Bloomberg', headline: 'Treasury yields steady ahead of auction', instruments: ['USDJPY', 'XAUUSD'], score: -0.08, actioned: false }
        ],
        trades: [
            { id: 'T-0912', closedAt: now - 4.6 * HOUR, instrument: 'EURUSD', side: 'long', lots: 0.10, entry: 1.0804, exit: 1.0842, pnl: 684.00, holdHours: 6.1, reason: 'ECB dovish minutes +0.62 with RSI confirmation; TP at 1.5R.' },
            { id: 'T-0911', closedAt: now - 26 * HOUR, instrument: 'XAUUSD', side: 'short', lots: 0.05, entry: 2436.00, exit: 2428.40, pnl: 684.00, holdHours: 3.4, reason: 'Risk-on reversal after ceasefire headline -0.58; mean-revert setup.' },
            { id: 'T-0910', closedAt: now - 29 * HOUR, instrument: 'GBPUSD', side: 'long', lots: 0.10, entry: 1.2712, exit: 1.2694, pnl: -324.00, holdHours: 2.2, reason: 'Retail sales beat +0.51 — stopped out on spike reversal. Logged as signal-quality miss.' },
            { id: 'T-0909', closedAt: now - 50 * HOUR, instrument: 'USDJPY', side: 'long', lots: 0.10, entry: 155.20, exit: 155.84, pnl: 741.60, holdHours: 8.0, reason: 'BoJ hold + carry sentiment +0.66; trailed stop to 1R.' },
            { id: 'T-0908', closedAt: now - 55 * HOUR, instrument: 'EURUSD', side: 'short', lots: 0.10, entry: 1.0861, exit: 1.0874, pnl: -234.00, holdHours: 1.5, reason: 'German IFO miss -0.47 — chopped out in range. Threshold review flagged.' },
            { id: 'T-0907', closedAt: now - 73 * HOUR, instrument: 'XAUUSD', side: 'long', lots: 0.05, entry: 2398.10, exit: 2412.90, pnl: 1332.00, holdHours: 11.3, reason: 'Safe-haven cluster +0.69 across 3 sources inside 20 min.' }
        ],
        backtests: [
            {
                id: 'BT-007', ranAt: now - 2 * 24 * HOUR, label: 'Sentiment threshold sweep 0.35-0.65',
                period: '2025-01-01 → 2025-06-30', instruments: ['EURUSD', 'GBPUSD'],
                config: 'LLM sentiment, 0.45 threshold, ATR stops, 1R/1.5R',
                trades: 214, winRate: 0.54, totalReturn: 0.083, maxDrawdown: -0.041, sharpe: 1.21,
                verdict: 'promising', note: 'Edge concentrated in London session; overnight signals near-random.'
            },
            {
                id: 'BT-006', ranAt: now - 5 * 24 * HOUR, label: 'Headline-only vs full-article scoring',
                period: '2025-01-01 → 2025-03-31', instruments: ['EURUSD'],
                config: 'Headline-only scoring, 0.50 threshold',
                trades: 96, winRate: 0.49, totalReturn: -0.006, maxDrawdown: -0.062, sharpe: -0.11,
                verdict: 'no edge', note: 'Headline-only too noisy. Full-article scoring materially better.'
            },
            {
                id: 'BT-005', ranAt: now - 9 * 24 * HOUR, label: 'Baseline: sentiment signal sanity check',
                period: '2024-07-01 → 2024-12-31', instruments: ['EURUSD', 'XAUUSD', 'USDJPY'],
                config: 'Raw signal, no technical filter, fixed 30-pip stops',
                trades: 402, winRate: 0.51, totalReturn: 0.012, maxDrawdown: -0.088, sharpe: 0.24,
                verdict: 'weak', note: 'Signal alone barely positive. Technical confirmation required.'
            }
        ],
        riskDefaults: {
            riskPerTradePct: 1.0,
            maxDailyLossPct: 3.0,
            dailyTarget: 0,
            dailyTargetStretch: 0,
            targetGivebackPct: 20,
            targetLossPct: 50,
            maxOpenPositions: 3,
            sentimentThreshold: 0.45,
            instruments: ['EURUSD', 'GBPUSD', 'USDJPY', 'XAUUSD'],
            tradingWindow: { start: '07:00', end: '21:00', timezone: 'UTC' },
            killSwitch: false
        }
    };

    const RISK_SETTINGS_KEY = 'argus_risk_settings';

    // Deep-copy + provenance stamp so callers can't mutate the source and
    // every payload declares where it came from.
    function serve(data) {
        return Promise.resolve({
            source: 'mock',
            fetchedAt: Date.now(),
            data: JSON.parse(JSON.stringify(data))
        });
    }

    return {
        init: function () {
        },

        /**
         * Backend connection seam. Returns the live client once one exists;
         * null while the portal runs on mock data.
         */
        getSupabase: function () {
            return (typeof window !== 'undefined' && typeof window.getSupabaseClient === 'function')
                ? window.getSupabaseClient()
                : null;
        },

        /** True once a real backend serves this portal. */
        isLive: function () {
            return typeof _appRouter !== 'undefined' && _appRouter.hasBackend() && !!this.getSupabase();
        },

        // ── Bot / account ───────────────────────────────────────────────
        getBotStatus: async function () {
            if (this.isLive()) {
                const { data, error } = await this.getSupabase()
                    .from('bot_status').select('*').eq('id', 1).maybeSingle();
                if (!error && data) {
                    const lastHeartbeat = data.last_heartbeat ? Date.parse(data.last_heartbeat) : null;
                    let state = data.state;
                    // A live state with a dead pulse means the process died
                    // without standing down — report that honestly. Cycles
                    // stretch past a minute under market load, and the
                    // watchdog restarts anything quiet for 5 — so only a
                    // pulse older than 4 minutes is a real corpse.
                    if ((state === 'running' || state === 'paused') &&
                        (!lastHeartbeat || Date.now() - lastHeartbeat > 240000)) {
                        state = 'stale';
                    }
                    return {
                        state: state,
                        stage: data.stage,
                        mode: data.mode,
                        broker: data.broker,
                        brokerConnected: data.broker_connected,
                        newsFeedConnected: data.news_feed_connected,
                        lastHeartbeat: lastHeartbeat
                    };
                }
                if (error) console.error('getBotStatus:', error.message);
            }
            const res = await serve(MOCK.botStatus);
            return res.data;
        },

        /** Latest MT5 account snapshot; null while no snapshot exists yet. */
        getAccountSummary: async function () {
            if (this.isLive()) {
                const { data, error } = await this.getSupabase()
                    .from('account_snapshots').select('*')
                    .order('at', { ascending: false }).limit(1).maybeSingle();
                if (error) { console.error('getAccountSummary:', error.message); return null; }
                if (!data) return null;
                return {
                    currency: data.currency,
                    balance: Number(data.balance),
                    equity: Number(data.equity),
                    marginUsed: Number(data.margin_used),
                    openPnl: Number(data.open_pnl),
                    todayPnl: Number(data.today_pnl),
                    broker: data.broker
                };
            }
            const res = await serve(MOCK.accountSummary);
            return res.data;
        },

        getEquityCurve: async function ({ sinceMs = 24 * 3600 * 1000 } = {}) {
            if (this.isLive()) {
                const since = new Date(Date.now() - sinceMs).toISOString();
                // Most recent 1000 snapshots in the window (desc + reverse),
                // thinned to ≤400 points for drawing.
                const { data, error } = await this.getSupabase()
                    .from('account_snapshots').select('at, equity')
                    .gte('at', since).order('at', { ascending: false }).limit(1000);
                if (error) { console.error('getEquityCurve:', error.message); return []; }
                const rows = (data || []).reverse()
                    .map(r => ({ t: Date.parse(r.at), equity: Number(r.equity) }));
                if (rows.length > 400) {
                    const stride = Math.ceil(rows.length / 400);
                    return rows.filter((_, i) => i % stride === 0 || i === rows.length - 1);
                }
                return rows;
            }
            const res = await serve(MOCK.equityCurve);
            return res.data;
        },

        /** Open positions = trades with no close yet. */
        getOpenPositions: async function () {
            if (this.isLive()) {
                const { data, error } = await this.getSupabase()
                    .from('trades').select('*').is('closed_at', null)
                    .order('opened_at', { ascending: false });
                if (error) { console.error('getOpenPositions:', error.message); return []; }
                const factors = await this.getRandPerPointFactors();
                return (data || []).map(r => ({
                    id: r.ref, instrument: r.instrument, side: r.side,
                    lots: Number(r.lots), entry: Number(r.entry),
                    randPerPoint: randPerPoint.forTrade(r.lots, r.instrument, factors),
                    current: null, pnl: Number(r.pnl || 0), currency: r.currency || 'USD',
                    openedAt: Date.parse(r.opened_at), reason: r.reason,
                    sl: r.sl == null ? null : Number(r.sl),
                    tp: r.tp == null ? null : Number(r.tp),
                    note: r.note || '',
                    peakPct: Number(r.peak_pct || 0),
                    estTpUsd: r.est_tp_usd == null ? null : Number(r.est_tp_usd),
                    estSlUsd: r.est_sl_usd == null ? null : Number(r.est_sl_usd)
                }));
            }
            const res = await serve(MOCK.openPositions);
            return res.data;
        },

        getRecentDecisions: async function ({ limit = 10 } = {}) {
            if (this.isLive()) {
                const { data, error } = await this.getSupabase()
                    .from('decisions').select('*')
                    .order('at', { ascending: false }).limit(limit);
                if (error) { console.error('getRecentDecisions:', error.message); return []; }
                return (data || []).map(r => ({
                    at: Date.parse(r.at), instrument: r.instrument,
                    action: r.action, detail: r.detail
                }));
            }
            const res = await serve(MOCK.decisions.slice(0, limit));
            return res.data;
        },

        // ── Signals (Stage 2) ───────────────────────────────────────────
        getSignals: async function ({ limit = 100, instrument = null, minAbsScore = 0 } = {}) {
            let rows;
            if (this.isLive()) {
                let query = this.getSupabase()
                    .from('signals').select('*')
                    .order('at', { ascending: false }).limit(limit);
                if (instrument) query = query.contains('instruments', [instrument]);
                const { data, error } = await query;
                if (error) { console.error('getSignals:', error.message); return []; }
                rows = (data || []).map(r => ({
                    id: r.id,
                    at: Date.parse(r.at), source: r.source, headline: r.headline,
                    instruments: r.instruments || [], score: Number(r.score), actioned: r.actioned,
                    kind: r.kind || 'news',
                    outcome: r.outcome_correct === undefined ? null : r.outcome_correct,
                    outcomeReturn: r.outcome_return == null ? null : Number(r.outcome_return),
                    humanVerdict: r.human_verdict || null
                }));
            } else {
                rows = MOCK.signals.filter(s => !instrument || s.instruments.includes(instrument));
            }
            if (minAbsScore > 0) {
                rows = rows.filter(s => Math.abs(s.score) >= minAbsScore);
            }
            const res = await serve(rows.slice(0, limit));
            return res.data;
        },

        // ── Rands per point ─────────────────────────────────────────────
        // The owner reads what a point is worth, not lots (2026-10-28).
        // One point per 1.0 lot is measured from closed trades (see
        // rand-per-point.js) and cached for ten minutes.
        _rppFactors: null,
        _rppAt: 0,
        getRandPerPointFactors: async function () {
            if (!this.isLive()) return {};
            if (this._rppFactors && Date.now() - this._rppAt < 10 * 60 * 1000) {
                return this._rppFactors;
            }
            const { data, error } = await this.getSupabase()
                .from('trades').select('instrument, side, lots, entry, exit, pnl')
                .not('closed_at', 'is', null)
                .order('closed_at', { ascending: false }).limit(80);
            if (error) {
                console.error('getRandPerPointFactors:', error.message);
                return this._rppFactors || {};
            }
            this._rppFactors = randPerPoint.factorsFromClosed(data || []);
            this._rppAt = Date.now();
            return this._rppFactors;
        },

        /** "R 4.62 / pt", or a dash when the value is not known (never a guess). */
        formatRandPerPoint: function (value, currency = 'ZAR') {
            if (value == null || !isFinite(value)) return '—';
            return this.formatMoney(value, currency) + ' / pt';
        },

        // ── Trades (Stage 4) ────────────────────────────────────────────
        // The full log: open positions (closed_at null, live floating P&L
        // refreshed by the runner) and closed trades together.
        getTrades: async function ({ limit = 100 } = {}) {
            if (this.isLive()) {
                const { data, error } = await this.getSupabase()
                    .from('trades').select('*')
                    .order('opened_at', { ascending: false }).limit(limit);
                if (error) { console.error('getTrades:', error.message); return []; }
                const factors = await this.getRandPerPointFactors();
                return (data || []).map(r => ({
                    id: r.ref,
                    openedAt: Date.parse(r.opened_at),
                    closedAt: r.closed_at ? Date.parse(r.closed_at) : null,
                    instrument: r.instrument,
                    side: r.side, lots: Number(r.lots), entry: Number(r.entry),
                    randPerPoint: randPerPoint.forTrade(r.lots, r.instrument, factors),
                    exit: r.exit == null ? null : Number(r.exit),
                    pnl: Number(r.pnl || 0), currency: r.currency || 'USD',
                    holdHours: Number(r.hold_hours || 0), reason: r.reason,
                    sl: r.sl == null ? null : Number(r.sl),
                    tp: r.tp == null ? null : Number(r.tp),
                    setupKey: r.setup_key || null,
                    note: r.note || '',
                    closeReason: r.close_reason || null,
                    peakPct: Number(r.peak_pct || 0),
                    isTest: !!r.is_test,
                    origin: r.origin || (r.is_test ? 'test' : 'manual')
                }));
            }
            const res = await serve(MOCK.trades.slice(0, limit));
            return res.data;
        },

        // ── Bot brain (chart-trend analysis, human-correctable) ─────────
        getBrainState: async function () {
            if (!this.isLive()) return [];
            const { data, error } = await this.getSupabase()
                .from('brain_state').select('*').order('symbol');
            if (error) { console.error('getBrainState:', error.message); return []; }
            return (data || []).map(r => ({
                symbol: r.symbol, at: Date.parse(r.at), score: Number(r.score),
                summary: r.summary, indicators: r.indicators || {}
            }));
        },

        getPlaybook: async function () {
            if (!this.isLive()) return [];
            const { data, error } = await this.getSupabase()
                .from('playbook').select('*')
                .order('trades', { ascending: false });
            if (error) { console.error('getPlaybook:', error.message); return []; }
            return (data || []).map(r => ({
                setupKey: r.setup_key,
                description: r.description,
                trades: Number(r.trades),
                wins: Number(r.wins),
                totalPnl: Number(r.total_pnl),
                btTrades: Number(r.bt_trades || 0),
                btWins: Number(r.bt_wins || 0),
                btReturnPct: Number(r.bt_return_pct || 0),
                updatedAt: Date.parse(r.updated_at)
            }));
        },

        getEconEvents: async function ({ limit = 8 } = {}) {
            if (!this.isLive()) return [];
            const { data, error } = await this.getSupabase()
                .from('econ_events').select('*')
                .gte('at', new Date(Date.now() - 30 * 60000).toISOString())
                .order('at', { ascending: true })
                .limit(limit);
            if (error) { console.error('getEconEvents:', error.message); return []; }
            return (data || []).map(r => ({
                title: r.title,
                at: Date.parse(r.at),
                impact: r.impact,
                forecast: r.forecast,
                previous: r.previous
            }));
        },

        getBrainSettings: async function () {
            if (!this.isLive()) return null;
            const { data, error } = await this.getSupabase()
                .from('brain_settings').select('*').eq('id', 1).maybeSingle();
            if (error || !data) { if (error) console.error('getBrainSettings:', error.message); return null; }
            return {
                minOpinion: Number(data.min_opinion),
                horizonMinutes: data.horizon_minutes,
                cooldownMinutes: data.cooldown_minutes,
                wTrend: Number(data.w_trend),
                wRsi: Number(data.w_rsi),
                wMomentum: Number(data.w_momentum),
                wStructure: Number(data.w_structure != null ? data.w_structure : 0.25),
                selfTune: !!data.self_tune,
                learnWeights: !!data.learn_weights
            };
        },

        saveBrainSettings: async function (s) {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const { error } = await this.getSupabase()
                .from('brain_settings')
                .update({
                    min_opinion: s.minOpinion,
                    horizon_minutes: s.horizonMinutes,
                    cooldown_minutes: s.cooldownMinutes,
                    w_trend: s.wTrend,
                    w_rsi: s.wRsi,
                    w_momentum: s.wMomentum,
                    w_structure: s.wStructure,
                    self_tune: s.selfTune,
                    learn_weights: s.learnWeights,
                    updated_at: new Date().toISOString()
                })
                .eq('id', 1);
            return error ? { success: false, error: error.message } : { success: true };
        },

        /** File an override: trade the bot's lean despite the threshold.
         *  The runner executes it within a cycle (~20s). */
        requestOverride: async function (instrument, side) {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const { error } = await this.getSupabase()
                .from('commands')
                .insert({ kind: 'open_override', instrument: instrument, side: side });
            return error ? { success: false, error: error.message } : { success: true };
        },

        // ── MetaApi key desk ────────────────────────────────────────────
        // The key is a secret: credential_submissions is insert-only for the
        // portal (a key can be filed, never read back), so everything here
        // that READS names its columns and none of it returns a token.

        /** What the bot says about the key in use. None of it is secret. */
        getBrokerKeyStatus: async function () {
            if (!this.isLive()) return { live: false };
            const { data, error } = await this.getSupabase()
                .from('bot_status')
                .select('metaapi_account_id, metaapi_token_expires, metaapi_token_source, broker_connected, last_heartbeat')
                .eq('id', 1).maybeSingle();
            if (error || !data) {
                if (error) console.error('getBrokerKeyStatus:', error.message);
                return { live: true, known: false };
            }
            const expires = data.metaapi_token_expires ? Date.parse(data.metaapi_token_expires) : null;
            // The bot always sets the source when it publishes, so an empty
            // expiry WITH a source is an unlimited key, not "not reported yet".
            const reported = !!data.metaapi_token_source;
            return {
                live: true,
                known: expires !== null || reported,
                never: expires === null && reported,
                accountId: data.metaapi_account_id || null,
                expiresAt: expires,
                daysLeft: expires === null ? null : Math.floor((expires - Date.now()) / 86400000),
                source: data.metaapi_token_source || null,
                brokerConnected: !!data.broker_connected
            };
        },

        /** Test a pasted key against MetaApi from the browser. Files nothing.
         *  `accountId` is the pasted account; blank means the one the bot uses. */
        testMetaApiKey: async function (token, accountId) {
            const pasted = typeof accountId === 'string' ? accountId.trim() : '';
            const status = pasted ? null : await this.getBrokerKeyStatus();
            return metaApiKey.test(token, pasted || (status && status.accountId));
        },

        /** File a key (and, optionally, the account it is for) for the bot to
         *  pick up. Re-checks the shapes first: the account id is allowlisted
         *  here as well as by the database CHECK and the bot. */
        submitMetaApiKey: async function (token, accountId) {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const offline = metaApiKey.check(token);
            if (!offline.ok) return { success: false, error: offline.message };
            const row = { provider: 'metaapi', token: token.trim() };
            const id = typeof accountId === 'string' ? accountId.trim() : '';
            if (id) {
                if (!metaApiKey.ACCOUNT_ID.test(id)) {
                    return { success: false, error: 'That does not look like a MetaApi account id (letters, digits and dashes).' };
                }
                row.account_id = id;
            }
            // No .select(): the insert returns nothing, and the token is
            // never echoed back.
            const { error } = await this.getSupabase()
                .from('credential_submissions')
                .insert(row);
            return error ? { success: false, error: error.message } : { success: true };
        },

        /** Newest submissions and what the bot did with them. `unavailable`
         *  means the table is not there yet (migration not applied). */
        getKeySubmissions: async function ({ limit = 5 } = {}) {
            if (!this.isLive()) return { rows: [], unavailable: true };
            const { data, error } = await this.getSupabase()
                .from('credential_submissions')
                .select('id, at, status, result, account_id, token_expires, processed_at')
                .eq('provider', 'metaapi')
                .order('id', { ascending: false })
                .limit(limit);
            if (error) {
                console.error('getKeySubmissions:', error.message);
                return { rows: [], unavailable: true };
            }
            return { rows: data || [], unavailable: false };
        },

        /** The header kill switch — targeted flip, nothing else touched. */
        setRunWindow: async function (startIso, endIso) {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const { error } = await this.getSupabase()
                .from('risk_settings')
                .update({ run_start: startIso, run_end: endIso,
                          updated_at: new Date().toISOString() })
                .eq('id', 1);
            return error ? { success: false, error: error.message } : { success: true };
        },

        requestModifyPosition: async function (instrument, ref, sl, tp) {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const { error } = await this.getSupabase().from('commands').insert({
                kind: 'modify_position', instrument: instrument,
                payload: { ref: ref, sl: sl, tp: tp } });
            return error ? { success: false, error: error.message } : { success: true };
        },

        requestClosePosition: async function (instrument, ref) {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const { error } = await this.getSupabase().from('commands').insert({
                kind: 'close_position', instrument: instrument,
                payload: { ref: ref } });
            return error ? { success: false, error: error.message } : { success: true };
        },

        getCandles: async function (symbol, fromMs, toMs) {
            if (!this.isLive()) return [];
            const { data, error } = await this.getSupabase()
                .from('market_candles').select('time,close')
                .eq('symbol', symbol).eq('timeframe', '1m')
                .gte('time', new Date(fromMs).toISOString())
                .lte('time', new Date(toMs).toISOString())
                .order('time', { ascending: true }).limit(1000);
            if (error) { console.error('getCandles:', error.message); return []; }
            return (data || []).map(r => ({ t: Date.parse(r.time), c: Number(r.close) }));
        },

        saveCloseReason: async function (ref, reason) {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const sb = this.getSupabase();
            const { error } = await sb.from('trades')
                .update({ close_reason: reason }).eq('ref', ref);
            // attach the why to the graded human_exit signal too, so the
            // weekly review can score reasons against reality
            await sb.from('signals')
                .update({ raw: { ref: ref, reason: reason } })
                .eq('kind', 'human_exit').contains('raw', { ref: ref });
            return error ? { success: false, error: error.message } : { success: true };
        },

        saveTradeNote: async function (ref, note) {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const { error } = await this.getSupabase().from('trades')
                .update({ note: note }).eq('ref', ref);
            return error ? { success: false, error: error.message } : { success: true };
        },

        setSessionOnly: async function (enabled) {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const { error } = await this.getSupabase()
                .from('risk_settings')
                .update({ session_only: enabled,
                          updated_at: new Date().toISOString() })
                .eq('id', 1);
            return error ? { success: false, error: error.message } : { success: true };
        },

        setKillSwitch: async function (engaged) {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const { error } = await this.getSupabase()
                .from('risk_settings')
                .update({ kill_switch: engaged, updated_at: new Date().toISOString() })
                .eq('id', 1);
            return error ? { success: false, error: error.message } : { success: true };
        },

        /** Human correction on one opinion: 'agree' | 'disagree' | null. */
        setSignalVerdict: async function (id, verdict) {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const { error } = await this.getSupabase()
                .from('signals').update({ human_verdict: verdict }).eq('id', id);
            return error ? { success: false, error: error.message } : { success: true };
        },

        // ── Risk settings (Stage 4/5 controls) ──────────────────────────
        getRiskSettings: async function () {
            if (this.isLive()) {
                const { data, error } = await this.getSupabase()
                    .from('risk_settings').select('*').eq('id', 1).maybeSingle();
                if (!error && data) {
                    return {
                        riskPerTradePct: Number(data.risk_per_trade_pct),
                        maxDailyLossPct: Number(data.max_daily_loss_pct),
                        dailyTarget: Number(data.daily_target ?? 0),
                        dailyTargetStretch: Number(data.daily_target_stretch ?? 0),
                        targetGivebackPct: Number(data.target_giveback_pct ?? 20),
                        targetLossPct: Number(data.target_loss_pct ?? 50),
                        dayBankedOn: data.day_banked_on || null,
                        daySoftOn: data.day_soft_on || null,
                        maxOpenPositions: data.max_open_positions,
                        sentimentThreshold: Number(data.sentiment_threshold),
                        defaultSlPct: Number(data.default_sl_pct ?? 0.5),
                        defaultTpPct: Number(data.default_tp_pct ?? 0.75),
                        pilotEnabled: !!data.pilot_enabled,
                        pilotMinScore: Number(data.pilot_min_score ?? 0.5),
                        lotMultiplier: Number(data.lot_multiplier ?? 1),
                        runStart: data.run_start ? Date.parse(data.run_start) : null,
                        runEnd: data.run_end ? Date.parse(data.run_end) : null,
                        sessionOnly: !!data.session_only,
                        instruments: data.instruments || [],
                        tradingWindow: {
                            start: data.trading_window_start,
                            end: data.trading_window_end,
                            timezone: data.trading_window_tz
                        },
                        killSwitch: data.kill_switch
                    };
                }
                if (error) console.error('getRiskSettings:', error.message);
            }
            try {
                const raw = localStorage.getItem(RISK_SETTINGS_KEY);
                if (raw) {
                    return Object.assign({}, MOCK.riskDefaults, JSON.parse(raw));
                }
            } catch (e) { /* fall through to defaults */ }
            const res = await serve(MOCK.riskDefaults);
            return res.data;
        },

        saveRiskSettings: async function (settings) {
            if (this.isLive()) {
                const { error } = await this.getSupabase()
                    .from('risk_settings')
                    .update({
                        risk_per_trade_pct: settings.riskPerTradePct,
                        max_daily_loss_pct: settings.maxDailyLossPct,
                        daily_target: settings.dailyTarget,
                        daily_target_stretch: settings.dailyTargetStretch,
                        target_giveback_pct: settings.targetGivebackPct,
                        target_loss_pct: settings.targetLossPct,
                        max_open_positions: settings.maxOpenPositions,
                        sentiment_threshold: settings.sentimentThreshold,
                        default_sl_pct: settings.defaultSlPct,
                        default_tp_pct: settings.defaultTpPct,
                        pilot_min_score: settings.pilotMinScore,
                        lot_multiplier: settings.lotMultiplier,
                        pilot_enabled: settings.pilotEnabled,
                        instruments: settings.instruments,
                        trading_window_start: settings.tradingWindow.start,
                        trading_window_end: settings.tradingWindow.end,
                        trading_window_tz: settings.tradingWindow.timezone,
                        updated_at: new Date().toISOString()
                    })
                    .eq('id', 1);
                if (error) return { success: false, error: error.message };
                return { success: true };
            }
            try {
                localStorage.setItem(RISK_SETTINGS_KEY, JSON.stringify(settings));
                return { success: true };
            } catch (e) {
                return { success: false, error: e.message };
            }
        },

        /** Clears both day-target marks (the hard bank and the soft
         *  target-reached stop) so the bot trades again today — for when
         *  the target is raised mid-session. */
        resumeTradingToday: async function () {
            if (!this.isLive()) return { success: false, error: 'no backend' };
            const { error } = await this.getSupabase()
                .from('risk_settings')
                .update({
                    day_banked_on: null,
                    day_soft_on: null,
                    updated_at: new Date().toISOString()
                })
                .eq('id', 1);
            return error ? { success: false, error: error.message } : { success: true };
        },

        // ── Shared formatting helpers ───────────────────────────────────
        // Each currency formats in its own convention: ZAR per the company
        // standard ('R ' + en-ZA, same as FruitLive), USD American-style.
        formatMoney: function (value, currency = 'ZAR') {
            const symbol = currency === 'ZAR' ? 'R ' : (currency === 'USD' ? '$' : currency + ' ');
            const locale = currency === 'ZAR' ? 'en-ZA' : 'en-US';
            const sign = value < 0 ? '-' : '';
            return sign + symbol +
                Math.abs(value).toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
        },

        formatSignedMoney: function (value, currency = 'ZAR') {
            return (value >= 0 ? '+' : '') + this.formatMoney(value, currency);
        },

        /** Absolute time: HH:MM:SS today, "6 Aug 13:20" otherwise. */
        formatClock: function (ts) {
            if (!ts || isNaN(ts)) return '—';
            const d = new Date(ts);
            const sameDay = d.toDateString() === new Date().toDateString();
            if (sameDay) {
                return d.toLocaleTimeString('en-GB',
                    { hour: '2-digit', minute: '2-digit', second: '2-digit' });
            }
            return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) + ' ' +
                d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
        },

        formatTimeAgo: function (ts) {
            const mins = Math.max(0, Math.round((Date.now() - ts) / 60000));
            if (mins < 1) return 'just now';
            if (mins < 60) return mins + 'm ago';
            const hours = Math.floor(mins / 60);
            if (hours < 24) return hours + 'h ' + (mins % 60) + 'm ago';
            return Math.floor(hours / 24) + 'd ago';
        },

        escapeHtml: function (str) {
            return String(str == null ? '' : str)
                .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
        }
    };
};

var dataFunctions = _dataFunctions();
