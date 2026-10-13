# Argus Admin Portal — the Watch Desk

Browser dashboard for monitoring and (eventually) controlling the argus bot.
Follows the company admin-portal standard (appRouter + data functions + module
folders + Phoenix theme convention), with an aesthetic of its own — Greek, for
the hundred-eyed watchman. Four themes, picked from the topbar menu
(persisted in localStorage, managed by `js/themes.js`):

- **Aegean** (default) — white marble, gold and Aegean blue
- **Nyx** — dark: night over the Aegean (navy, not black)
- **Amphora** — cream and terracotta, Greek pottery
- **Olive Grove** — soft olive and gold

The brand mark is a **beacon tripod** (`icons/argus-beacon.svg`, plus inline
SVGs in `index.html`): in myth, news of Troy's fall reached the city of Argos
overnight by a chain of beacon fires — the original news network. The frieze's
beacon doubles as the bot-state indicator: the flame lights gold while the bot
runs.

Each theme is a CSS-variable block in `css/main.css`; chart mark colors are
validated per surface and modules read them as tokens, so new themes only
touch that one file plus a ThemeManager entry.

**The portal is live** against the shared Supabase project (`Argus`,
`lbjpfocprggmfenaivhk`): bot state, risk settings, signals, trades, backtests
and account snapshots all come from the database. The bot writes with the
service role key; the portal reads with the anon key (RLS enforced). The
mock dataset in `data-functions.js` only serves when no backend is configured
(the topbar shows a `MOCK DATA` badge in that case). The Risk & Settings page
writes to the DB — the bot picks up the kill switch within one heartbeat.

## Run it

Any static file server works (the router `fetch()`es module HTML, so opening
`index.html` from `file://` will not):

```bash
cd admin-portal
python3 -m http.server 8080
# → http://localhost:8080            (deep link: http://localhost:8080/?route=trades)
```

## Architecture

The company SPA pattern — no framework, no build step:

| Piece | Role |
|---|---|
| `index.html` | Shell: topbar, frieze nav (horizontal band, no sidebar), `#content-area`, footer. Loads the scripts in order. |
| `js/appRouter-core.js` | Global `_appRouter`; **single source of truth** for backend credentials (empty until a DB lands). |
| `js/appRouter.js` | Admin routing: fetches `appRouteConfig.json`, injects module HTML/CSS/JS into `#content-area`, calls the module's `initialize*()`. |
| `js/appRouteConfig.json` | Route table: `basePath`, `defaultRoute`, per-route `html`/`js`/`css` lists. |
| `js/data-functions.js` | **The only data access layer.** All getters are async and mock-backed; swap their bodies when the backend lands and modules don't change. |
| `js/app.js` | Bootstrap: starts the router, keeps topbar/sidebar chrome in sync. |
| `css/main.css` | Theme. `--phoenix-*` variables per company convention; argus tokens under `--ag-*`. |
| `vendor/phoenix/` | Phoenix theme placeholders (company convention — real styling lives in `main.css`). |

## Modules

Each route is a folder under `modules/<name>/{html,css,js}` whose JS defines a
global `initialize<Name>()` registered in `appRouter.js`:

| Route | Maps to plan stage | Shows |
|---|---|---|
| `dashboard` (Overwatch) | all | Bot/connection state, account tiles, 30-day equity curve, open positions, decision feed |
| `signals` | Stage 2 | Scored headlines with diverging sentiment bars, instrument/strength filters |
| `trades` | Stage 4 | Closed-trade record; click a row for its reasoning (feeds the WhatsApp `explain` command later) |
| `backtests` | Stage 3 | Run cards with trades/win-rate/return/max-DD/Sharpe and an honest verdict |
| `settings` | Stage 4/5 | Risk parameters (localStorage-backed for now), environment info, ground rules |

### Adding a module

1. Create `modules/<name>/html/<name>.html`, `css/<name>.css`, `js/<name>.js`
   (the JS defines `initialize<Name>()`).
2. Add the route to `js/appRouteConfig.json`.
3. Register the initializer in `appRouter.js` → `initializeModule`.
4. Add a sidebar link in `index.html` (`<a route="<name>">`).
5. Get data only through `dataFunctions.*` — never fetch directly from a module.

## Backend contract

- Credentials live ONLY in `js/appRouter-core.js` (`ENVIRONMENTS`); the anon
  key is public by design — RLS is the boundary.
- `js/supabase-client.js` exposes `getSupabaseClient()`; `data-functions.js`
  is the only caller. Every getter falls back to honest empty states when a
  table is empty (no trades yet ≠ mock trades).
- Bot state honesty: a `running` row whose heartbeat is older than 60s is
  reported as `stale — no heartbeat`.
- **Still to do when auth lands:** restore the signin gate in `index.html` +
  `appRouter.js` (placeholders marked; FruitLive is the reference), and drop
  the dev-only anon UPDATE policy on `risk_settings`.
